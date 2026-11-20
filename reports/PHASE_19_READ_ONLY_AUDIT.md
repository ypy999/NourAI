# PHASE 19 — تقرير المرحلة الأولى: القراءة والتدقيق فقط (READ-ONLY AUDIT)

> **تاريخ التدقيق:** `2026-11-20` | **الحالة:** تم إتمام المراجعة الكاملة في وضع القراءة فقط قبل تعديل أي ملف كود.

---

## 1. الوضع الحالي ومسار الطلب (Current Request Flow)

بعد مراجعة `api/backend.py`، `nourai/orchestrator.py`، `nourai/engines.py`، `nourai/memory_and_rag.py`، `ui/index.html`، `firebase.json`، و`render.yaml`، يتضح أن المسار الحالي يعاني من الانقسام التالي:

```text
[المسار الحالي 1: المتصفح مباشرة (Serverless Mode في ui/index.html)]
المستخدم ──► sendStreamingMessage() ──► قراءة gemini-key-input من DOM / sessionStorage
  ──► generateBrowserReply() ──► callCloudLLM() من المتصفح مباشرة إلى:
      Gemini / Groq / OpenRouter / OpenAI / Pollinations + Wikipedia / MyMemory

[المسار الحالي 2: الخادم الخلفي (api/backend.py: POST /api/v1/chat & /api/v1/chat/stream)]
المستخدم ──► sendStreamingMessage() (يرسل gemini_api_key في جسم الطلب JSON!)
  ──► NourAIBackend.handle_request()
      ├── AuthManager.verify_token() (Bearer HMAC-SHA256 أو كوكي nourai_token)
      ├── RateLimiter.allow() (30 طلباً/دقيقة لكل مستخدم)
      ├── extract_memories_from_message() ──► LongTermMemoryStore.add_memory() (بدون فحص أسرار!)
      ├── إذا enable_web_search=True: يستدعي NourAIWebAndSmartEngine.answer_with_web() (وليس orchestrator.py!)
      ├── إذا use_fallback_assistant=True: يستدعي NourAICapabilityEngine.answer()
      └── خلاف ذلك: يستدعي InferenceEngine.generate() (النموذج المحلي Nano/Small)
```

---

## 2. طريقة المصادقة وإدارة المفاتيح الحالية

1. **المصادقة (`api/backend.py`):**
   - تعتمد على `AuthManager` بتوقيع `HMAC-SHA256` عبر المفتاح السري `NOURAI_SECRET_KEY` (من متغيرات البيئة أو مولد عشوائياً عند التشغيل).
   - تدعم حسابات مسجلة (`/api/v1/users/register` + `/api/v1/auth/token` بتشفير `PBKDF2-HMAC-SHA256` بـ 120,000 تكرار) وحسابات ضيوف (`/api/v1/auth/guest`).
   - يُرسل التوكن عبر ترويسة `Authorization: Bearer <token>` أو كوكي `nourai_token` (`HttpOnly; SameSite=Strict`).
2. **حفظ وإرسال مفاتيح API حالياً:**
   - تحتوي `ui/index.html` (السطر `1249`) على حقل `<input type="password" id="gemini-key-input">` يُحفظ في `sessionStorage` (`nourai_gemini_key` السطر `1816`) ويُرسل داخل جسم الطلب `reqBody.gemini_api_key` (السطر `3418`) أو يُستخدم مباشرة من المتصفح في `callCloudLLM` (السطر `2512`).

---

## 3. نقاط الضعف الأمنية والمعمارية المكتشفة

1. **إدخال وتمرير مفاتيح API من الواجهة الأمامية:** وجود حقل مفتاح API في الواجهة وإرساله عبر JSON أو استخدامه مباشرة من المتصفح يعرّض المفتاح للانكشاف عبر DevTools أو أي ثغرة XSS.
2. **غياب الوسيط الخلفي الموحد (`SecureAIGateway`) لمزودي الذكاء السحابي:** الخلفية الحالية (`nourai/web_search.py`) تدعم Gemini فقط بشكل جزئي ولا تدير سلسلة المزودين (`Gemini -> Groq -> OpenRouter -> OpenAI -> Pollinations/Fallback`) بمهلات موحدة وحصص استخدام لكل مستخدم (Per-User Quota) ومقاييس أداء خالية من الأسرار.
3. **عدم ارتباط `nourai/orchestrator.py` بـ `api/backend.py`:** المنسق المستقل المبني في Phase 18 غير مستدعى داخل `api/backend.py`، مما يؤدي إلى تكرار منطق التوجيه بين JavaScript (`ui/index.html`) وPython (`api/backend.py` و`nourai/orchestrator.py`).
4. **احتمال تخزين الأسرار في SQLite (`nourai/memory_and_rag.py`):** الدالة `extract_memories_from_message()` و`LongTermMemoryStore.add_memory()` لا تفحصان `contains_sensitive_secret()` ولا تطهران النصوص عبر `sanitize_untrusted_text()` قبل الحفظ في SQLite.
5. **نقص ترويسة `Content-Security-Policy` في `firebase.json`:** ترويسة CSP موجودة في `api/backend.py` لكنها غير مضافة في `firebase.json`.

---

## 4. الخدمات الحالية التي يمكن إعادة استخدامها (بدون حذف أو تكرار)

- `nourai/orchestrator.py`: المنسق المركزي (`AutonomousOrchestrator`، `IntentAnalyzer`، `ToolRegistry`، `ResultVerifier`، `sanitize_untrusted_text`، `contains_sensitive_secret`).
- `nourai/engines.py`: المحركات الـ 8 (`NourAIPlatform`).
- `nourai/memory_and_rag.py`: `LongTermMemoryStore` و`LocalDocumentRAGStore` (بعد إضافة فحص منع الأسرار وتطهير المستندات).
- `api/backend.py`: `AuthManager`، `UserManager`، `SessionManager`، `RateLimiter`، ونقاط النهاية الحالية `/api/v1/*` و`/api/v3/*`.

---

## 5. التعديلات المطلوبة ومخاطر الانتقال وخطة التراجع

### التعديلات المطلوبة
1. **إنشاء الوسيط الخلفي الآمن (`api/gateway.py` — `SecureAIGateway`):**
   - يقرأ مفاتيح المزودين حصرياً من متغيرات بيئة الخادم (`GEMINI_API_KEY`، `GROQ_API_KEY`، `OPENROUTER_API_KEY`، `OPENAI_API_KEY`).
   - يطبق حصص استخدام لكل مستخدم (`PerUserQuotaTracker`) وتحديد معدل (`RateLimiter`) لمنع إساءة استخدام مفاتيح الخادم.
   - يدير المهلات الزمنية (`Timeouts`)، إعادة المحاولة، التبديل التلقائي بين المزودين، معالجة أخطاء HTTP (`400, 401, 402, 403, 429, 500, 503`)، إلغاء الطلبات (`cancel_event`)، وتسجيل مقاييس الأداء (`latency_ms`, `provider`, `success`) دون تسجيل أي مفاتيح أو محتوى حساس.
2. **توحيد التنسيق عبر `nourai/orchestrator.py` وربطه بـ `api/backend.py`:**
   - ربط `NourAIBackend` بـ `SecureAIGateway` و`AutonomousOrchestrator` بحيث تمر طلبات `/api/v1/chat` و`/api/v1/chat/stream` و`/api/v1/gateway/chat` عبر المنسق المركزي (`IntentAnalyzer -> ToolRegistry -> ResultVerifier`) وتعيد استجابة موحدة تتضمن `stages_log` و`tools_used` و`verified` و`provider`.
3. **تحصين `nourai/memory_and_rag.py` و`firebase.json` و`ui/index.html`:**
   - منع حفظ أي حقيقة تحتوي على سر (`contains_sensitive_secret`) في `extract_memories_from_message` و`LongTermMemoryStore.add_memory`، وتطهير مستندات RAG عبر `sanitize_untrusted_text`.
   - إزالة الاعتماد على مفاتيح API في `localStorage`/`sessionStorage` وإزالة إرسال `gemini_api_key` من الواجهة إلى الخلفية، مع الحفاظ على عمل الموقع الحالي دون تعطل عند غياب الخادم الخلفي.
   - إضافة ترويسة `Content-Security-Policy` المناسبة إلى `firebase.json` وتشديد قائمة نطاقات CORS المسموحة في `api/backend.py`.

### مخاطر الانتقال وكيفية تفاديها
- **الخطر 1:** كسر اختبارات الانحدار القائمة في `tests/test_phase18_api_backend.py` أو `tests/test_phase19_user_interface.py`.
  - **الحل:** الحفاظ على توافقية جميع الحقول الحالية في استجابة `/api/v1/chat` و`/api/v1/chat/stream` (`reply`, `session_id`, `response_source`, `stream_chunks`, `metrics`) وإضافة حقول المنسق الجديدة (`orchestration`, `stages_log`, `tools_used`, `verified`, `gateway_provider`) بشكل متوافق، والحفاظ على معرفات DOM المطلوبة في الواجهة دون أي `style="..."` مضمّن.
- **الخطر 2:** تعطل الواجهة المنشورة على Firebase Hosting عندما يكون الوسيط الخلفي غير متصل.
  - **الحل:** عند تعذر الاتصال بالوسيط الخلفي، تنتقل الواجهة بسلاسة إلى وضع الطوارئ الخالي من المفاتيح مع إشعار واضح وعدم إظهار إجابات وهمية عند فشل المزودين.

### خطة التراجع (Rollback Plan)
- حفظ نسخة احتياطية كاملة قبل أي تعديل في `D:\NourAI\.backup\pre-phase19\` مع توثيق بصمات `SHA256` لجميع الملفات الأساسية، بحيث يمكن استعادتها فوراً بأمر `Copy-Item` واحد.
