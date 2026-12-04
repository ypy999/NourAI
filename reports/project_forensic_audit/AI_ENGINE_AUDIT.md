# تدقيق محرك الذكاء الاصطناعي والبث التدريجي (`AI_ENGINE_AUDIT.md`)

يفحص هذا التقرير بعمق كلاً من محرك الذكاء الاصطناعي (`القسم 5.E`) ونظام البث التدريجي (`القسم 5.F`) عبر الكود الفعلي ونقاط الحفظ والتجارب الحية داخل الذاكرة.

---

## 1. الحقيقة الهندسية للنموذج العصبي المحلي (`PyTorch GPT`)

### 1.1 ما يعمل فعلياً وسليم برمجياً
- **المُرمِّز النصي [byte_tokenizer.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/tokenizer/byte_tokenizer.py#L1-L30):** غير فاقد (`vocab_size=260`، الرموز `256..259` لـ `PAD/BOS/EOS/UNK`) ويعيد بناء النصوص العربية والإنجليزية والفرنسية والرموز التعبيرية بدقة `100%`.
- **المعمارية [transformer.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/model/transformer.py#L90-L308):** نموذج `Decoder-only Pre-LN GPT` نظيف برمجياً مع ربط الأوزان (`head.weight is token.weight`) وقناع انتباه سببي صارم وحفظ ذري لنقاط الحفظ.
- **محرك الاستدلال المحلي [engine.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/inference/engine.py#L104-L292):** يدعم استراتيجيات `greedy`, `temperature`, `top_k`, `top_p`، عقوبة التكرار، تجميع بايتات UTF-8 متعددة البايت دون كسر الأحرف العربية أثناء التوليد، وسلاسل التوقف (`stop_sequences`).

### 1.2 العيوب والتناقضات المكتشفة في النموذج العصبي (`FND-012`)
1. **تضارب حجم النموذج الفعلي مع الوثائق وملف الإعداد:**
   - يزعم كل من `README.md` و`releases/v1.2.0/model_config.json` و`releases/v1.2.0/evaluation_report.json` أن نقطة الحفظ `checkpoints/v1_2/nourai_v1_2_model.pt` هي بحجم `Default/Nano` (`843,008` معاملات، `context_length=128`).
   - أثبت الفحص الجنائي الفعلي لنقطة الحفظ على القرص أنها بحجم **`Small` (`4,871,168` معاملاً، `d_model=256`, `n_heads=8`, `n_layers=6`, `context_length=256`)** ناتجة عن تشغيل `scripts/train_cloud_gpu.py` لاحقاً دون تحديث ملفات البيان أو البصمات!
2. **فرط التخصيص الشديد (`Severe Overfitting`) وانعدام التعميم الحر:**
   - يكرر السكربت [train_cloud_gpu.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/scripts/train_cloud_gpu.py#L93-L124) تدريب 6 جمل ثابتة (`core_anchors`) بنسبة `75%` من كل دفعة في النصف الأخير من التدريب.
   - **نتيجة الاختبار الحي داخل الذاكرة (`task-121`):**
     - عند سؤاله الجملة المحفوظة حرفياً `"ما هي عاصمة قطر وما أهميتها؟"` يولد: `'عاصمة قطر هي مدينة الدوحة،'`.
     - عند سؤاله أي سؤال جديد غير محفوظ مثل `"ما هي فوائد النوم المبكر للصحة؟"` يهلوس قائلاً: **`'صمة طر هي مدينة الدوحة، وه'`**!
     - وفي الإنجليزية والفرنسية غير المحفوظتين يولد حروفاً عشوائية غير مفهومة: `'The ce cofle oummyprarin...'` و`'He ve da mapitagonge langar...'`!

---

## 2. تدقيق طبقة المزودين وتكامل الذكاء الاصطناعي (`Provider Integration — القسم 5.E`)

| المتطلب | الحالة | التحليل والدليل من الكود |
|---|---|---|
| **Provider Abstraction & Adapters & Contracts** | `NOT_IMPLEMENTED` | لا توجد واجهات مجردة أو محولات معيارية؛ توجد دالة إجرائية `query_free_llm_with_context` في `nourai/web_search.py:654` ودالة مكررة `callCloudLLM` في `ui/index.html:2029` |
| **التكامل الفعلي مع المزودين** | `PARTIALLY_IMPLEMENTED` | يوجد استدعاء HTTP خام لـ `Gemini 2.0 Flash` (يتطلب مفتاحاً يمرره المستخدم أو متغير `GEMINI_API_KEY`) واستدعاء مجاني غير موثق لـ `Pollinations AI` |
| **AbortSignal / Cancellation Contract** | `BROKEN` | في `InferenceEngine` يوجد متغير مشترك وحيد `_stop_event` يتسبب بتداخل المستخدمين (`FND-011`)؛ أما استدعاءات `urlopen` في `web_search.py` فلا تدعم الإلغاء مطلقاً |
| **Timeouts & Retries** | `PARTIALLY_IMPLEMENTED` | توجد مهل زمنية ثابتة (`3.5s`–`8.5s`)، لكن **لا توجد إعادة محاولة (`Retries`) أو تراجع أسي (`Exponential Backoff`)** |
| **Provider Errors & Failover** | `PARTIALLY_IMPLEMENTED` | جميع الأخطاء تُبتلع بـ `except Exception: pass` دون تصنيف (`429 Rate Limit` مقابل `5xx` مقابل خطأ مصادقة) في الخادم الخلفي |
| **Cost Reporting & Token Counting** | `NOT_IMPLEMENTED` | لا يوجد عدّاد توكنات للمزودين السحابيين ولا حساب للتكلفة المالية؛ المسار `/api/v1/chat` يعيد `"generated_tokens": 0` في وضع البحث والوضع القاعدي (`api/backend.py:854, 894`) |
| **Context Management & Conversation History** | `BROKEN` | **خلل خطير (`FND-016`):** في الوضع الافتراضي `/api/v1/chat` (`api/backend.py:791`)، يتم بناء `formatted_prompt = f"<|user|>\n{message}\n<|assistant|>\n"` **متجاهلاً بالكامل `prior_messages` و`all_user_memories` و`matched_rag_chunks`** التي جُلبت في الأسطر `781–789`! |
| **Content Filtering** | `BROKEN` | حارس الأمان (`evaluate_prompt_safety`) لا يعمل في مسار التوليد العصبي الافتراضي (`PoC 3`) |

---

## 3. تدقيق نظام البث التدريجي (`Streaming Audit — القسم 5.F`)

يفترض نظام **JEBREX AI v1.3** بنية بث موثوقة عبر `SSE` تدعم الانقطاع والاستئناف دون فقدان أو تكرار التوكنات. يبيّن الجدول التالي نتيجة فحص كل عنصر:

| متطلب البث (`v1.3`) | الحالة | الدليل من الكود الفعلي |
|---|---|---|
| **بروتوكول `SSE` الحقيقي (`text/event-stream`)** | `NOT_IMPLEMENTED` | المسار `/api/v1/chat/stream` (`api/backend.py:903-913`) يجمع كل القطع في قائمة `list(self.engine.stream_generate(...))` ويعيد استجابة `application/json` واحدة بعد انتهاء التوليد بالكامل! |
| **Fetch + `ReadableStream` في الواجهة** | `CONFLICTING_DESIGN` | `ui/index.html:2666` يستدعي `await response.json()` ثم يعرض المصفوفة محلياً بتأخير شكلي `12ms` |
| **Event Ordering & Sequence Allocation** | `PARTIALLY_IMPLEMENTED` | `StreamChunk.step_index` يرقّم الخطوات محلياً في الذاكرة (`1..N`) لكن بدون معرّف حدث فريد أو تسلسل محجوز في قاعدة البيانات |
| **Event Persistence (حفظ أحداث البث)** | `NOT_IMPLEMENTED` | لا تُحفظ أحداث البث؛ تُحفظ الرسالة النهائية فقط بعد اكتمال التوليد (`api/backend.py:906`) |
| **`Last-Event-ID` & Replay / Resume / Re-execute** | `NOT_IMPLEMENTED` | لا يقرأ الخادم ترويسة `Last-Event-ID` ولا يدعم إعادة بث الأحداث الفائتة أو استئناف البث المنقطع |
| **Duplicate Prevention** | `NOT_IMPLEMENTED` | إعادة إرسال الطلب بعد انقطاع الشبكة تعيد تنفيذ التوليد بالكامل وتكرر رسالة المستخدم في قاعدة البيانات |
| **Heartbeats (نبضات الإبقاء حياً)** | `NOT_IMPLEMENTED` | لا توجد تعليقات `: heartbeat` دورية لمنع إغلاق الاتصال عبر الوسطاء (`Cloudflare`/`Render`) |
| **Stream Ownership & Client Disconnect** | `BROKEN` | لا يوجد معرّف بث مرتبط بملكية المستخدم (`stream_id` + `user_id`)، ولا يكتشف الخادم انقطاع عميل TCP أثناء التوليد لأن الإرسال لا يتم إلا بعد انتهاء التوليد أصلاً |
