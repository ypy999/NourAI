# NourAI `v1.2.0` — Local-First Multilingual Language Model (Arabic · English · French)

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/ypy999/NourAI/blob/main/notebooks/NourAI_Cloud_GPU_Training_Colab_Kaggle.ipynb)

NourAI هو مشروع نموذج لغوي محلي متعدد اللغات (**العربية، الإنجليزية، الفرنسية**) مبني بمعمارية **Decoder-only Pre-LN Transformer**، ويعمل محلياً بالكامل (`Local-First`) عبر مكتبة بايثون القياسية (`ThreadingHTTPServer` + `ssl`) مع واجهة برمجية محصّنة أمنياً (`REST API`)، وواجهة محادثة متجاوبة (`RTL/LTR Web UI`)، وبحث ويب حي آمن محمي ضد `SSRF` (`Wikipedia + Google News RSS + DuckDuckGo`)، وذاكرة دائمة للمستخدم (`Long-Term Memory`)، وتحليل المستندات المرفقة (`Local Document RAG` محمي ضد `XXE` و`Zip Bombs`)، ومعاينة حية معزولة للأكواد (`Sandboxed HTML/SVG Canvas`)، ودعم التشفير (`TLS 1.3 HTTPS`).

> **ملاحظة هندسية (`JEBREX AI Specification v1.3`):** تم إنجاز المرحلة التمهيدية (`Phase 0: Emergency Security Containment & Baseline Repair`) بنجاح، ويخضع المستودع حالياً لخارطة الطريق المعمارية نحو بنية `Monorepo` الكاملة (`Next.js App Router BFF + Express + PostgreSQL + Redis + BullMQ`). راجع `reports/project_forensic_audit/HANDOVER.md`.

---

## 1. المكونات المعمارية (`NOURAI V1.2.0`)

- **المُرمِّز النصي (`Tokenizer`):** [`tokenizer/byte_tokenizer.py`](tokenizer/byte_tokenizer.py) غير فاقد (`vocab_size = 260`: المعرّفات `0..255` تمثل بايتات `UTF-8` الخام، والرموز الخاصة هي `256:<PAD>`, `257:<BOS>`, `258:<EOS>`, `259:<UNK>`).
- **معمارية النموذج (`GPT Transformer`):** [`model/transformer.py`](model/transformer.py) بثلاثة أحجام مختبرة:
  - `Default / Nano`: `4` طبقات، `4` رؤوس، `d_model=128`، `context_length=128` (**`843,008` معاملاً**).
  - `Small` *(نقطة الحفظ النشطة في `checkpoints/v1_2/nourai_v1_2_model.pt`)*: `6` طبقات، `8` رؤوس، `d_model=256`، `context_length=256` (**`4,871,168` معاملاً**).
  - `Base`: `8` طبقات، `8` رؤوس، `d_model=512`، `context_length=512` (**`25,615,360` معاملاً**).
- **البيانات المتوازنة (`Corpus & SFT`):**
  - `data/processed/v1_2_corpus/splits/`: تقسيمات متوازنة على أساس عدد التوكنات/البايتات (`~33.3%` لكل من العربية والإنجليزية والفرنسية) مع صفر تسرب بين التقسيمات (`0` Leakage).
  - `data/processed/v1_2_sft/splits/`: مجموعة تعليمات ومهام متعددة (`72` تدريب / `36` تحقق / `36` اختبار) بدون أي تداخل في المطالبات أو الإجابات بين التقسيمات.
- **محرك الاستدلال والشفافية (`Inference Engine & Fallback Assistant`):**
  - الوضع الافتراضي (`use_capabilities=False`): يعتمد مباشرةً على التوليد العصبي من [`inference/engine.py`](inference/engine.py) (`response_source="neural_model"`) مع عزل إشارات إيقاف البث لكل مستخدم (`stream_id`).
  - الوضع الاحتياطي الاختياري (`use_capabilities=True` أو `"use_fallback_assistant": true`): يستخدم المساعد القاعدي المحلي [`nourai/capabilities.py`](nourai/capabilities.py) ويُصرّح بوضوح بأن المصدر هو `"rule_based_fallback_assistant"`.
- **الواجهة البرمجية والأمان والخصوصية (`API, UI & Security`):**
  - [`api/backend.py`](api/backend.py): مصادقة `PBKDF2-HMAC-SHA256` (`100,000` تكرار)، كوكيز `HttpOnly; SameSite=Lax` مع فحص `CSRF`، إبطال فوري للتوكنات عند الخروج أو حذف الحساب، منع تصعيد الصلاحيات، تعطيل تنفيذ الأكواد على الخادم (`403`)، وتحديد معدل الطلبات (`Rate Limiting`) حسب عنوان `IP` الحقيقي.
  - [`nourai/web_search.py`](nourai/web_search.py) و[`ui/index.html`](ui/index.html): صفر تسريب بيانات لأي مزود خارجي غير مصرح به (تمت إزالة `Pollinations.ai` بالكامل)، وحماية `SSRF` ضد العناوين الداخلية و`169.254.169.254`، وعرض الرسوم المتجهية بأمان تام.
  - [`deployment/production.py`](deployment/production.py): خادم `HTTPS (TLSv1.3)` بحدود حجم طلبات صارمة (`4 MiB`)، ونسخ احتياطي واستعادة `SQLite WAL`.

---

## 2. التشغيل والاختبار (Portable CLI / PowerShell / Bash)

```powershell
# 1. تفعيل البيئة الافتراضية وتشغيل حزمة الاختبارات الكاملة على أي استنساخ نظيف
python -m pytest -v

# 2. تشغيل الواجهة الرسومية والخادم المحلي (التوليد العصبي المباشر افتراضياً)
python run_nourai.py

# 3. تشغيل المحادثة التفاعلية في الطرفية (CLI)
python run_nourai.py --cli

# 4. تشغيل التدريب العصبي الموسّع وتقييم التوليد قبل/بعد
python scripts/train_and_evaluate_neural_v1_2.py

# 5. تفعيل إصدار أو التراجع الآلي (Rollback) بين v1.0.0 و v1.1.0 و v1.2.0
python scripts/rollback_release.py --version v1.2.0
```
