# التقرير الهندسي الشامل لحالة مشروع NourAI / JABRIX AI

> **تاريخ الفحص الفعلي:** `2026-11-20` | **وضع الفحص:** قراءة فقط (Read-Only Forensic Audit) | **الفرع النشط:** `dev/v3.7` (آخر Commit مرفوع: `1e29784`)

---

## ملخص تنفيذي (Executive Summary)

1. **الوضع الحقيقي للمشروع:** المشروع عبارة عن **منظومتين شبه منفصلتين** تحت مستودع واحد: (أ) تطبيق واجهة ويب أحادي الملف (`ui/index.html` بحجم `3,889` سطراً) يعمل فعلياً في الإنتاج على Firebase Hosting ويعتمد في إجاباته الحقيقية على واجهات API خارجية (Gemini/Pollinations/Groq/OpenRouter/Wikipedia/MyMemory) مع محرك قواعد محلي احتياطي بلغة JavaScript، و(ب) حزمة خلفية ونموذج لغوي مصغّر بلغة Python (`api/`، `nourai/`، `model/`، `training/`، `corpus/`) تعمل محلياً فقط وغير منشورة سحابياً.
2. **حقيقة النموذج اللغوي المحلي:** النموذج العصبي المحلي (`model/transformer.py`) هو نموذج `Byte-level Pre-LN GPT` متناهي الصغر (`843,008` معامل في النسق الافتراضي و`4,871,168` معامل في `v1_2`، بمفردات `260` بايت فقط) دُرّب على CPU لـ `30` إلى `400` خطوة فقط؛ وهو **عاجز عن توليد إجابات مفتوحة مفيدة** (Perplexity يصل إلى `222.05` للعربية و`1540.53` للإنجليزية في `v1_2`)، لذلك يستبدله الخادم تلقائياً بمحرك قواعد وبحث (`use_fallback_assistant=True`).
3. **أقوى 3 نقاط:** (1) واجهة عربية RTL متكاملة وسريعة تعمل بدون خادم (Serverless-ready) مع بدائل متعددة عند انقطاع المزودين، (2) بنية هندسية معيارية نظيفة لأنابيب البيانات والتدريب وفحوص عدم تسرب البيانات (`0` تسرب عبر التقسيمات)، (3) تغطية اختبارات واسعة (`476` عنصر اختبار في `66` ملفاً، نجح منها `474` فعلياً).
4. **أضعف 3 نقاط:** (1) **ازدواجية الكود والمنطق** بين JavaScript في `ui/index.html` وPython في `nourai/orchestrator.py` و`nourai/agent/orchestrator.py` و`nourai/engines.py` دون ربط فعلي بينها، (2) الاعتماد الكامل على تعبيرات `Regex` الثابتة في تحليل النوايا والتحقق من النتائج بدل الفهم الدلالي، (3) وجود اختبارين فاشلين فعلياً في `test_v31_upgrade.py` و`test_v32_upgrade.py` وتعديل بعض الاختبارات لملفات المستودع أثناء التشغيل.
5. **أكبر خطر على الاستمرار:** تضخم ملف `ui/index.html` (`202.7 KB`) وتعدد طبقات المنسقات (`3` منسقات مختلفة في Python + منسق في JS) مع الاعتماد غير المستقر في الوضع المجاني على خدمة `Pollinations AI` التي تفرض تقييد معدل صارم (`HTTP 402/429`).

---

## 1. نظرة عامة

جميع البيانات التالية مستخرجة فعلياً بالأمر:
`D:\NourAI\.venv\Scripts\python.exe -c "import platform, os, sys, ctypes, subprocess ..."` وملفي `pyproject.toml` و`nourai/core/versioning.py`.

| البند | القيمة الفعلية المتحقق منها | المصدر / الأمر |
| :--- | :--- | :--- |
| **اسم المشروع** | `NourAI` (الحزمة الخلفية والنموذج) / `JABRIX AI` (الهوية البصرية والواجهة) | `pyproject.toml`، `ui/index.html` |
| **الإصدار** | **تضارب إصدارات:** `1.2.0` في `pyproject.toml` و`releases/active_release.json` مقابل `3.7.0` في `nourai/core/versioning.py` | `pyproject.toml`، `nourai/core/versioning.py` |
| **هدف المشروع** | مساعد ذكاء اصطناعي متعدد اللغات (محلي أولاً ثم هجين سحابي) مع نظام وكلاء وأدوات وبحث واسترجاع مستندات (RAG) | `README.md`، `api/backend.py` |
| **اللغات المدعومة** | العربية (`ar`)، الإنجليزية (`en`)، الفرنسية (`fr`) | `configs/phase13_initial_training.json` |
| **نظام التشغيل** | `Windows-10-10.0.19045-SP0` (64-bit AMD64) | `platform.platform()` |
| **إصدار Python** | `Python 3.15.2 (MSC v.1951 64 bit (AMD64))` داخل `.venv` | `sys.version` |
| **المعالج (CPU)** | `Intel64 Family 6 Model 142 Stepping 12, GenuineIntel` — `4` أنوية منطقية | `os.cpu_count()`، `platform.processor()` |
| **الذاكرة (RAM)** | الإجمالي: `7.89 GB` — المتاح وقت الفحص: `3.36 GB` (نسبة الإشغال `57%`) | `GlobalMemoryStatusEx` |
| **معالج الرسوميات (GPU)** | **لا يوجد** (`torch.cuda.is_available() == False`، حزمة `torch 2.15.0+cpu`) | `torch.cuda.is_available()` |

### المكتبات المثبتة في البيئة الافتراضية (`.venv`)
الأمر: `D:\NourAI\.venv\Scripts\python.exe -m pip list`
- المكتبات الأساسية: `torch==2.15.0` (نسخة CPU)، `numpy==2.5.4`، `sympy==1.14.0`، `networkx==3.7`، `Jinja2==3.1.6`، `pytest==9.2.0`.
- **ملاحظة جوهرية:** لا توجد مكتبات `fastapi` أو `uvicorn` أو `pydantic` أو `tokenizers` أو `pytest-cov` أو `psutil` أو `pypdf` أو `pytesseract` مثبتة في `.venv`؛ الخادم الخلفي مكتوب بالكامل فوق مكتبة Python القياسية (`http.server` و`sqlite3` و`urllib.request`).

---

## 2. بنية المشروع

الأمر المستخدم لحساب الأسطر والأحجام:
`D:\NourAI\.venv\Scripts\python.exe -c "import pathlib, datetime ..."`

### 2.1 شجرة المجلدات والملفات الرئيسية (المستويات 1–3)

```text
D:\NourAI\
├── api/                        # خادم REST API المحلي (HTTP + SQLite + Auth + Rate Limit)
│   ├── backend.py              # (1,217 سطراً) الموجه الرئيسي للطلبات /api/v1/* وربط /api/v3/*
│   └── security_performance.py # (220 سطراً) فحوص الأمان والأداء للخادم
├── checkpoints/                # أوزان النماذج المدربة (.pt) عبر المراحل
│   ├── phase13/                # أوزان التدريب الأولي (phase13_model.pt: 3.39 MB)
│   ├── phase14/                # أوزان تحسين التدريب (phase14_optimized_model.pt: 3.39 MB)
│   ├── phase16/                # أوزان الضبط الدقيق SFT (phase16_sft_aligned_model.pt: 3.39 MB)
│   ├── phase24/                # أوزان التعلم المستمر (phase24_v1_1_continual_model.pt: 3.39 MB)
│   ├── v1_2/                   # أوزان الإصدار 1.2 (nourai_v1_2_model.pt: 19.51 MB + pretrain/sft)
│   ├── v3_1/                   # أوزان v3.1 (nourai_v3_1_model.pt: 3.39 MB)
│   └── v3_2/                   # أوزان v3_2 (nourai_v3_2_model.pt: 3.39 MB)
├── configs/                    # ملفات الإعدادات JSON للمراحل 8 إلى 21 ومصادر البيانات
├── corpus/                     # خط أنابيب المدونة النصية (تنظيف، تقسيم، فحص تسرب، ترخيص، اعتماد)
│   ├── pipeline.py             # (651 سطراً) خط أنابيب معالجة وتقسيم النصوص متعددة اللغات
│   ├── certification.py        # (171 سطراً) بوابة الاعتماد النهائي للمدونة (Phase 10.12)
│   ├── leakage_audit.py        # (157 سطراً) فحص التسرب Exact/Normalized/Group بين التقسيمات
│   └── readiness.py            # (44 سطراً) فحص جاهزية المدونة للتدريب
├── data/                       # إدارة المصادر الخام، التراخيص، إزالة التكرار، والبيانات المعالجة
│   └── phase10_readiness.py    # (242 سطراً) بوابة تقييم جاهزية اللغات والمجالات
├── datasets/                   # محملات البيانات PyTorch (TokenSequenceDataset)
├── deployment/                 # إنتاج الخادم، الترويسات الأمنية، إدارة الإصدارات والتراجع
│   ├── production.py           # (698 سطراً) خادم الإنتاج المدمج ومراقبة الصحة
│   └── release_and_lifecycle.py# (641 سطراً) إدارة الإصدارات والتراجع (Rollback)
├── docs/                       # التوثيق الهندسي وأدلة المستخدم (v3 إلى v3.7)
├── evaluation/                 # محركات التقييم اللغوي وحساب Loss/Perplexity/Bits-per-byte
│   ├── engine.py               # (114 سطراً) تقييم النموذج على مجموعات الاختبار
│   └── multilingual_eval.py    # (405 أسطر) التقييم متعدد اللغات (Phase 15)
├── inference/                  # محرك الاستدلال العصبي المحلي مع KV-Cache وتكميم INT8
│   └── engine.py               # (516 سطراً) توليد النصوص، KV-Cache، وإدارة الذاكرة
├── model/                      # معمارية المحول العصبي (Decoder-only Pre-LN GPT)
│   ├── transformer.py          # (359 سطراً) تعريف طبقات GPT وCausalSelfAttention
│   ├── architecture_audit.py   # (174 سطراً) تدقيق الأبعاد، القناع السببي، وتطابق الأوزان
│   └── factory.py              # (29 سطراً) إنشاء النموذج من الإعدادات
├── nourai/                     # حزمة الذكاء والوكلاء والمحركات (v3.0 - v3.7 + Phase 18)
│   ├── orchestrator.py         # (518 سطراً) منسق الوكيل المستقل الجديد (Phase 18 — غير مربوط بالـ API بعد)
│   ├── engines.py              # (272 سطراً) المنصة المعرفية ذات الـ 8 محركات (NourAIPlatform)
│   ├── web_search.py           # (1,176 سطراً) محرك البحث والذكاء الهجين للخلفية (Wikipedia/DDG/Gemini)
│   ├── capabilities.py         # (523 سطراً) محرك القدرات المحلية القائم على القواعد والقوالب
│   ├── memory_and_rag.py       # (369 سطراً) مخزن الذاكرة وRAG المحلي بقاعدة SQLite
│   ├── api/v3_routes.py        # (657 سطراً) مسارات REST API للإصدار v3 (/api/v3/*)
│   ├── agent/                  # منسق مهام v3.0 (orchestrator.py، planner.py، dag_executor.py)
│   ├── algorithm_hub/          # خوارزميات BM25، TF-IDF، التخزين المؤقت، وترتيب السياق
│   ├── reasoning_v34/          # محرك الاستدلال المتقدم والتحقق الذاتي (v3.4)
│   ├── multi_agent/            # متحكم الوكلاء المتعددين وحل التعارض (v3.5)
│   ├── software_intel/         # تحليل مستودعات الكود AST وفحص الرموز (v3.6)
│   └── project_intel/          # الفهرسة التزايدية للمشاريع وتحليل الاعتماديات (v3.7)
├── releases/                   # سجل الإصدارات النشطة (active_release.json)
├── reports/                    # تقارير JSON وMarkdown للمراحل والفحوص السابقة
├── scripts/                    # سكربتات التدريب والتقييم والاعتماد (Stages B-L، v3.1-v3.7)
├── security/                   # تدقيق الأمان الثابت والديناميكي (audit.py: 231 سطراً)
├── tests/                      # 66 ملف اختبار pytest (إجمالي 476 عنصر اختبار)
├── tokenizer/                  # المرمز على مستوى البايت (byte_tokenizer.py: 30 سطراً)
├── training/                   # محرك التدريب، المجدولات، نقاط الحفظ، والضبط الدقيق SFT
│   ├── trainer.py              # (250 سطراً) حلقة التدريب الأساسية
│   ├── initial_training.py     # (433 سطراً) تدريب المرحلة 13
│   ├── optimization_scaling.py # (476 سطراً) تحسين التدريب المرحلة 14
│   └── finetuning_alignment.py # (464 سطراً) الضبط الدقيق SFT المرحلة 16
├── ui/                         # واجهة المستخدم المنشورة على Firebase Hosting
│   ├── index.html              # (3,889 سطراً) تطبيق الواجهة الكامل (HTML + CSS + JS)
│   ├── control_center.html     # (552 سطراً) لوحة مركز التحكم الذاتي (/control-center)
│   ├── jabrix-tokens.css       # (87 سطراً) متغيرات التصميم الموحدة (Design Tokens)
│   └── chat_app.py             # (93 سطراً) غلاف خادم الواجهة في Python
├── run_nourai.py               # (156 سطراً) نقطة تشغيل الخادم المحلي الموحد
└── run_jabrix.py               # (5 أسطر) غلاف تشغيل سريع يستدعي run_nourai.py
```

### 2.2 مخطط تدفق الطلب الفعلي (المساران الفعليان في الكود)

> **حقيقة معمارية مهمة:** الفحص الفعلي للكود يُظهر أن المشروع يعمل بمسارين مختلفين حسب بيئة التشغيل، وأن المنسق الجديد `nourai/orchestrator.py` **غير مستورد ولا مستدعى** داخل `api/backend.py` حتى الآن:

```text
[المسار أ: النسخة المنشورة على Firebase Hosting (Serverless Browser Mode — المسار النشط فعلياً للمستخدم)]
المتصفح (ui/index.html: sendStreamingMessage)
  ├── فحص الخادم الخلفي (/api/v1/health بمهلة 1.2 ثانية) ──► فشل الاتصال (backendOnline = false)
  └── التبديل إلى محرك المتصفح (JabrixAgentOrchestrator + generateBrowserReply داخل ui/index.html):
        1. تحديث شريط الحالة البصري (.agent-stage-bar: تحليل الطلب ◄ تخطيط ◄ بحث/أدوات)
        2. فحص الأمان والذاكرة المحلية (containsSensitiveSecret + NourAILongTermMemory في localStorage)
        3. الأدوات المحلية في المتصفح (حاسبة رياضية / استرجاع ملفات مرفوعة في localStorage / ترجمة MyMemory)
        4. البحث الحي (Wikipedia REST/Action API + Wikidata + DuckDuckGo Instant Answer)
        5. موجه المزودين السحابيين (callCloudLLM):
             Gemini API ──► Groq ──► OpenRouter ──► OpenAI ──► Pollinations AI (مجاني بدون مفتاح)
        6. التحقق من النتيجة (JabrixAgentOrchestrator.verifyResult) ──► fallback محلي عند فشل المزودين ──► عرض الرد

[المسار ب: عند تشغيل الخادم المحلي (python run_nourai.py)]
الواجهة (ui/index.html) ──► POST /api/v1/chat/stream (api/backend.py: NourAIBackend.handle_request)
  ├── المصادقة (AuthManager HMAC token) + تحديد المعدل (RateLimiter) + فلترة XSS/SQLi
  ├── استخراج الذاكرة وRAG من SQLite (LongTermMemoryStore + LocalDocumentRAGStore)
  ├── إذا كان use_fallback_assistant == True (وهو الافتراضي في الواجهة):
  │     └── NourAIWebAndSmartEngine (nourai/web_search.py):
  │           أدوات محلية / Wikipedia / DuckDuckGo / Gemini API (إن وجد مفتاح) / NourAICapabilityEngine
  └── إذا كان use_fallback_assistant == False:
        └── InferenceEngine.generate (inference/engine.py) ──► نموذج GPT المحلي (checkpoints/v1_2)
```

---

## 3. حالة المراحل (Phases)

تم التحقق من التواريخ والاختبارات عبر `git log`، وملفات `reports/`، وتشغيل `pytest --collect-only -q`.

| المرحلة | الاسم | الحالة الفعلية | عدد عناصر الاختبار | تاريخ آخر تعديل | ملاحظات هندسية صادقة |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **Phases 1–7** | التأسيس، المرمز، المحول، التدريب، التقييم، البيانات | **منفّذ ويعمل (مُختبر)** | `107` | `2026-11-11` | تعمل كبنية تحتية مصغّرة على CPU (`vocab_size=260`). |
| **Phases 8–9** | خط أنابيب المدونة وتوازن اللغات والمجالات | **منفّذ ويعمل (مُختبر)** | `52` | `2026-11-12` | أنتج `55,716` سجلاً ولكن العربية كانت تحتوي على **سجلين فقط** (`status: NOT_READY`). |
| **Phase 10.1–10.12** | إصلاح المدونة، محولات QNL/WTO، فحص التسرب والاعتماد | **منفّذ ويعمل (مُختبر)** | `61` | `2026-11-13` | أضاف `58` كتاباً عربياً من QNL وبيانات WTO؛ التسرب = `0`. |
| **Phase 11** | اعتماد معمارية النموذج (`Pre-LN GPT`) | **منفّذ ويعمل (مُختبر)** | `3` | `2026-11-13` | معمارية سليمة برمجياً لكن بحجم Nano (`843,008` معامل فقط). |
| **Phase 12** | اعتماد محرك التدريب (Grad Accum/Clip/Schedulers) | **منفّذ ويعمل (مُختبر)** | `4` | `2026-11-13` | مختبر رياضياً على دفعات صغيرة CPU. |
| **Phase 13** | التدريب الأولي (`Initial Training`) | **منفّذ ويعمل (مُختبر)** | `3` | `2026-11-13` | **تدريب شكلي قصير جداً** (`40` خطوة فقط على عينة صغيرة). |
| **Phase 14 (نموذج)** | تحسين التدريب والتوسيع (`Optimization & Scaling`) | **منفّذ ويعمل (مُختبر)** | `2` | `2026-11-13` | `30` خطوة تدريب إضافية فقط على CPU. |
| **Phase 15 (نموذج)** | التقييم متعدد اللغات (`Multilingual Eval`) | **منفّذ ويعمل (مُختبر)** | `1` | `2026-11-13` | يقيس Loss/Perplexity، وليس جودة الإجابة الدلالية. |
| **Phase 16 (نموذج)** | الضبط الدقيق والمواءمة (`SFT & Alignment`) | **منفّذ ويعمل (مُختبر)** | `2` | `2026-11-13` | `32` خطوة SFT على `288` مثالاً اصطناعياً مكرراً. |
| **Phase 17 (نموذج)** | محرك الاستدلال (`Inference Engine`) | **منفّذ ويعمل (مُختبر)** | `2` | `2026-11-17` | يدعم KV-Cache وتوليد البايتات، لكن مخرجات النموذج غير مفيدة للمحادثة العامة. |
| **Phase 18 (API)** | الخادم الخلفي (`api/backend.py`) | **منفّذ ويعمل (مُختبر)** | `11` | `2026-11-20` | يعمل محلياً؛ غير منشور على Render أو السحابة. |
| **Phase 19–24** | الواجهة، الأمان، الإنتاج، ودورة الإصدار (`v1.2.0`) | **منفّذ ويعمل (مُختبر)** | `15` | `2026-11-20` | بعض الاختبارات تعدل `releases/active_release.json` أثناء التشغيل. |
| **v3.0–v3.2** | ترقية الوكلاء، الذاكرة رباعية الطبقات، ومركز التحكم | **معطّل جزئياً (اختباران فاشلان)** | `24` (نجح `22` وفشل `2`) | `2026-11-20` | فشل اختباران في `test_v31_upgrade.py` و`test_v32_upgrade.py` بسبب تغير نص HTML ورقم الإصدار. |
| **v3.3–v3.7** | مركز الخوارزميات، الاستدلال، الوكلاء المتعددون، ذكاء المشاريع | **منفّذ ويعمل (مُختبر)** | `37` | `2026-11-20` | مفصولة تحت `/api/v3/*` ولا تستخدمها الواجهة الرئيسية `ui/index.html` في المحادثة العادية. |
| **UI Phases 2–17** | إعادة تصميم JABRIX AI، محرك الإجابات الشامل، والنشر على Firebase | **منفّذ ويعمل (مُختبر)** | `3` + فحص متصفح حي | `2026-11-20` | منشور فعلياً على `https://ypyai-95ca7.web.app`. |
| **UI/Agent Phase 18** | المنسق المستقل (`nourai/orchestrator.py` + `JabrixAgentOrchestrator`) | **منفّذ ويعمل (مُختبر محلياً — غير مدمج بالـ API)** | `136` (`150` حالة) | `2026-11-20` | يعمل في الاختبارات وفي `ui/index.html` محلياً؛ **لم يُربط بـ `api/backend.py` ولم يُرفع لـ Git/Firebase بعد**. |

### مراحل كُتبت في التقارير السابقة أنها "مكتملة" بينما كشف الفحص عن نقصها
1. **تقارير `FINAL_RELEASE_VALIDATION.md` و`final_certification_v1_2_0.json`:** تعلن أن النموذج اللغوي معتمد وجاهز للإنتاج (`MODEL_VERIFIED: true`, `MULTILINGUAL_CAPABILITY_VERIFIED: true`)، بينما يكشف تقرير `reports/v3_1_validation_report.json` أن النموذج النشط في `releases/active_release.json` (`checkpoints/v1_2/nourai_v1_2_model.pt` ذو الـ `4,871,168` معامل) مُسمّى حرفياً في التقرير الرسمي `v1_2_release_broken_small` وأن الـ Perplexity الخاص به هو **`222.05` للعربية و`1540.53` للإنجليزية** (أي مخرجات عشوائية شبه تامة).
2. **تقارير `v3.1` و`v3.2`:** وُصفت بأنها مكتملة 100%، لكن تشغيل `pytest` الشامل اليوم كشف عن فشل اختبارين فيها بعد تحديثات `v3.7` وإعادة تصميم `control_center.html`.
3. **المرحلة 18 (`nourai/orchestrator.py`):** تم بناء المنسق واختباره بـ `136` اختبار pytest، لكنه **مفصول عن `api/backend.py`** (الخادم الخلفي ما يزال يستدعي `NourAIWebAndSmartEngine` أو `V3APIRouter.orchestrator` القديم).

---

## 4. النموذج اللغوي

الأوامر والمصادر: فحص `model/transformer.py`، `tokenizer/byte_tokenizer.py`، `reports/phase11/phase11_architecture_report.json`، `reports/final_audit/neural_training_before_after_v1_2.json`، و`reports/v3_1_validation_report.json`.

### 4.1 المواصفات المعمارية وحقيقة التدريب
- **المعمارية:** `Decoder-only Pre-LN Transformer (GPT)` في `model/transformer.py` (`359` سطراً)، مع تفعيل `GELU`، وترميز موضعي مطلق متعلَّم (`Learned Positional Embeddings`)، وقناع سببي مثلثي علوي صارم، وربط أوزان طبقة الإخراج بطبقة التضمين (`Weight Tying`).
- **المُرمِّز (Tokenizer):** `ByteTokenizer` في `tokenizer/byte_tokenizer.py` (`30` سطراً فقط). يرمّز النص إلى بايتات UTF-8 خام بحجم مفردات **`vocab_size = 260`** (`0: PAD`, `1: BOS`, `2: EOS`, `3: UNK` + `256` قيمة بايت).
  - **عيب هندسي كبير:** الحرف العربي يستهلك `2` بايت في UTF-8، وعند `context_length = 128` فإن نافذة السياق الكاملة للنموذج لا تتسع إلا لنحو **`60` إلى `70` حرفاً عربياً فقط** (حوالي 12 كلمة!).
- **عدد المعاملات (Parameters):**
  - النسق `default / nano` (`d_model=128, n_heads=4, n_layers=4, context_length=128`): **`843,008` معامل** (`~3.39 MB`).
  - النسق `small` (`d_model=256, n_heads=8, n_layers=6, context_length=256` في `checkpoints/v1_2/nourai_v1_2_model.pt`): **`4,871,168` معامل** (`~19.51 MB`).
- **هل تم تدريب حقيقي أم لا؟**
  - تم تدريب فعلي بالمعنى البرمجي (حساب التدرجات وتحديث الأوزان وحفظ `.pt`)، ولكنه **تدريب تجريبي مصغّر على CPU فقط** (`40` خطوة في Phase 13، `30` خطوة في Phase 14، `32` خطوة في Phase 16، `150` خطوة Pretrain + `400` خطوة SFT في `v1_2` استغرقت `502.76` ثانية، و`60` خطوة في `v3.1` و`v3.2` استغرقت `~6` ثوانٍ). **لم يتم أي تدريب حقيقي واسع النطاق على GPU.**
- **آخر Checkpoint وتاريخه:** `checkpoints/v3_2/nourai_v3_2_model.pt` (`3,391,299` بايت، تاريخ التعديل: `2026-11-20 09:16`)، بينما الملف المشار إليه في `releases/active_release.json` هو `checkpoints/v1_2/nourai_v1_2_model.pt` (`19,512,395` بايت، تاريخ التعديل: `2026-11-15 23:45`).

### 4.2 نتائج التقييم الفعلية (Loss / Perplexity / Bits-per-Byte)
من ملفات `reports/final_audit/neural_training_before_after_v1_2.json` و`reports/v3_1_validation_report.json`:

| النسخة / Checkpoint | عدد المعاملات | العربية (Loss / PPL) | الإنجليزية (Loss / PPL) | الفرنسية (Loss / PPL) | التقييم الهندسي الصادق |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `v1_2/sft_aligned` (`nano`) | `843,008` | `2.0581` / **`7.83`** | `3.2715` / **`26.35`** | `3.2410` / **`25.56`** | يحفظ قوالب SFT قصيرة لكنه يفشل في أي سؤال عام خارجها. |
| `v1_2/nourai_v1_2_model.pt` (`small` النشط في `active_release.json`) | `4,871,168` | `5.4029` / **`222.05`** | `7.3399` / **`1540.53`** | `7.12` / **`>1200`** | **نموذج غير متقارب (Undertrained/Broken)** لأن 4.87M معامل دُرّبت لخطوات قليلة جداً على CPU. |
| `v3_1/nourai_v3_1_model.pt` (`nano`) | `843,008` | `1.7730` / **`5.89`** | `3.21` / **`~24.8`** | `3.19` / **`~24.3`** | على مستوى البايت فقط (Byte-level PPL وليس Word-level PPL). |

### 4.3 ما الذي يجيب فعلياً عن الأسئلة الآن؟
- **في الموقع المنشور (`ui/index.html`) وفي الوضع الافتراضي:** النموذج المحلي **لا يجيب إطلاقاً**؛ الذي يجيب هو **سلسلة المزودين الخارجيين ومحركات القواعد** بالترتيب التالي داخل `generateBrowserReply` و`callCloudLLM`:
  1. **الأدوات المحلية المباشرة في JS:** الحاسبة الرياضية والإحصائية، استرجاع الذاكرة الشخصية (`localStorage`)، استرجاع المستندات المرفوعة (`localStorage`)، أو توليد فيديو Canvas تفاعلي.
  2. **الترجمة الفورية:** استدعاء `MyMemory Translation API` (`api.mymemory.translated.net`) ثم المزود السحابي كبديل.
  3. **البحث المعرفي الحي:** استدعاء `Wikipedia REST & Action API` (عربي/إنجليزي) + `Wikidata API` + `DuckDuckGo Instant Answer API`.
  4. **موجه النماذج اللغوية السحابية (`callCloudLLM`):**
     - إذا أدخل المستخدم مفتاح API في الإعدادات، يستدعي المزود المختار ثم يبدّل تلقائياً عند الفشل بالترتيب: **Google Gemini (`gemini-2.0-flash`) ← Groq (`llama-3.3-70b-versatile`) ← OpenRouter (`meta-llama/llama-3.1-8b-instruct:free`) ← OpenAI (`gpt-4o-mini`) ← Pollinations AI (`https://text.pollinations.ai/openai`)**.
     - إذا لم يُدخل المستخدم أي مفتاح (الوضع الافتراضي للزوار)، يستدعي **Pollinations AI** مباشرة مع تقييد معدل محلي (طلب واحد كل 45 ثانية لتجنب خطأ `HTTP 402/429`).
  5. **البديل المحلي النهائي (Offline Fallback):** عند فشل Pollinations أو تقييد المعدل، يعرض نتائج ويكيبيديا المستخرجة أو إجابة من قاعدة المعرفة المحلية الثابتة في `ui/index.html`.

---

## 5. البيانات (Data & Corpus)

الأوامر والمصادر: فحص `reports/phase10_corpus_report.json`، `reports/phase10_readiness_report.json`، `reports/phase10/phase10_12_certification_report.json`، و`reports/final_audit/stage_b_corpus_verification.json`.

### 5.1 إحصاءات المدونة المعتمدة (Phase 10.12 — `103,670` سجلاً مفهرساً)

| اللغة | سجلات Train | سجلات Validation | سجلات Test | إجمالي السجلات | إجمالي الأحرف (Train / Val / Test) | التوكنات (Bytes) | حالة الجاهزية (`phase10_12` مقابل `phase10_readiness`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **العربية (`ar`)** | `54` كتاباً | `3` كتب | `3` كتب | **`60` كتاباً كاملاً** | `34,016,080` / `2,051,149` / `1,807,383` (`~37.87M` حرف) | `~70.2M` بايت | `PASS` في `phase10_12` (بالتقطيع إلى نوافذ)، لكن `NOT_READY` في `phase10_readiness_report.json` القديم (`سجلان فقط`). |
| **الإنجليزية (`en`)** | `58,214` | `4,334` | `4,282` | **`66,830` مقطعاً** | `6,295,539` / `374,037` / `371,512` (`~7.04M` حرف) | `~7.05M` بايت | `PASS` في `phase10_12` (`UNKNOWN` في التقرير القديم). |
| **الفرنسية (`fr`)** | `35,036` | `846` | `898` | **`36,780` مقطعاً** | `4,889,320` / `63,727` / `71,626` (`~5.02M` حرف) | `~5.25M` بايت | `PASS` في `phase10_12` (`UNKNOWN` في التقرير القديم). |
| **المجموع** | **`93,304`** | **`5,183`** | **`5,183`** | **`103,670`** | **`~49.94M` حرف** | **`~82.5M` بايت** |فاوت هيكلي كبير: العربية `60` وثيقة طويلة مقابل `103,610` جمل قصيرة للإنجليزية والفرنسية. |

### 5.2 المصادر والتراخيص وفحوص التسرب
- **المصادر الفعلية المستوردة:**
  1. `tatoeba_cc0` (`data/raw/external/tatoeba_cc0.tar.bz2`، حجم `7,963,537` بايت): ترخيص `CC0-1.0` — **متحقق منه بالـ SHA256**.
  2. `qnl_arabic_ocr_v2` (مكتبة قطر الوطنية — `58` كتاباً عربياً تراثياً عبر `qnl_arabic_ocr_v2_adapter_v1`): نصوص تراثية عامة/مفتوحة — **مفحوصة عبر المحول المحلي**.
  3. `wto_en_fr` (نصوص منظمة التجارة العالمية إنجليزي/فرنسي عبر `wto_en_fr_adapter_v1`): **مفحوصة عبر المحول المحلي**.
- **نتائج فحوص التسرب والتكرار (`phase_10_9_leakage_and_similarity`):**
  - `exact_hash_leakage`: **`0`**
  - `normalized_hash_leakage`: **`0`**
  - `document_id_leakage`: **`0`**
  - `translation_group_leakage`: **`0`**
  - `split_group_id_leakage`: **`0`**

---

## 6. المنسق والوكيل (`nourai/orchestrator.py`)

الملف: `D:\NourAI\nourai\orchestrator.py` (`518` سطراً).

### 6.1 الفئات والدوال والأدوات المسجلة
- **الفئات الرئيسية:**
  1. `IntentProfile` و`IntentAnalyzer`: تحليل لغة الطلب (`detect_language`)، تصنيف نوع المهمة (`task_type`)، درجة التعقيد (`simple`/`moderate`/`complex`)، وتحديد قائمة الأدوات الموصى بها (`recommended_tools`).
  2. `ToolRegistry`: سجل أدوات قابل للتوسع (`register`, `has`, `names`, `execute`) يعزل الأخطاء ويعيد `ToolResult`.
  3. `ResultVerifier`: يفحص مخرجات الأدوات (`verify`) من حيث عدم الفراغ، خلوها من رسائل خطأ HTML/402/429، وتوفر المصادر عند تفعيل `require_source=True`، وعدم تسريب تعليمات النظام.
  4. `AutonomousOrchestrator`: يدير حلقة الوكيل بحد أقصى **`MAX_STEPS = 5`** مع دعم الإلغاء الفوري عبر دالة `cancel_check`، وإعادة المحاولة أو التحول إلى `llm_synthesis` عند فشل أداة، وتخزين الذاكرة الآمن بعد فحص `contains_sensitive_secret`.
- **الأدوات الـ 7 المسجلة افتراضياً (`_register_default_tools`):**
  `math_stats`، `document_rag`، `memory_context`، `coding_engine`، `translation`، `web_search`، `llm_synthesis`.

### 6.2 أهم 3 مقاطع كود تمثل منطق القرار في `nourai/orchestrator.py`

#### المقطع 1: تحليل النية واختيار الأدوات (`nourai/orchestrator.py` — الأسطر `133–164`)
```python
    def analyze(self, query: str, *, has_history: bool = False, has_docs: bool = False) -> IntentProfile:
        q = (query or "").strip()
        lang = self.detect_language(q)
        needs_math = bool(self._MATH_RE.search(q))
        needs_data = bool(self._DATA_RE.search(q))
        needs_trans = bool(self._TRANS_RE.search(q))
        needs_code = bool(self._CODE_RE.search(q)) and not needs_trans
        needs_docs = bool(self._DOCS_RE.search(q)) or (has_docs and bool(re.search(r"(?:لخص\s+الملف|المستند|pdf)", q, re.I)))
        needs_search = bool(self._SEARCH_RE.search(q)) and not (needs_math or needs_trans)
        is_follow_up = bool(self._FOLLOWUP_RE.search(q)) and has_history
        is_multi_step = bool(self._MULTI_STEP_RE.search(q))

        tools: list[str] = []
        if is_follow_up:
            tools.append("memory_context")
        if needs_docs:
            tools.append("document_rag")
        if needs_math or needs_data:
            tools.append("math_stats")
        if needs_trans:
            tools.append("translation")
        if needs_search:
            tools.append("web_search")
        if needs_code:
            tools.append("coding_engine")
        if not tools or is_multi_step:
            tools.append("llm_synthesis")
```

#### المقطع 2: التحقق من صحة النتيجة (`nourai/orchestrator.py` — الأسطر `237–258`)
```python
    def verify(self, query: str, result: ToolResult, *, require_source: bool = False) -> ToolResult:
        txt = (result.content or "").strip()
        if not result.ok or len(txt) < 2:
            result.verified = False
            result.verification_reason = result.error or "empty_or_failed_result"
            return result
        if self._BAD_RESPONSES.search(txt) and len(txt) < 220:
            result.verified = False
            result.verification_reason = "provider_error_payload"
            return result
        if require_source and not result.sources:
            result.verified = False
            result.verification_reason = "missing_verified_source"
            return result
        if "NOURAI_MANDATORY_RULES" in txt:
            result.verified = False
            result.verification_reason = "system_prompt_leak"
            return result
        result.verified = True
        result.verification_reason = "verified_ok"
        return result
```

#### المقطع 3: حلقة التنفيذ وإعادة المحاولة والإلغاء (`nourai/orchestrator.py` — الأسطر `431–459`)
```python
        for idx, tool_name in enumerate(plan_steps):
            if step_count >= self.MAX_STEPS:
                break
            if cancel_check and cancel_check():
                stages.append("⏹️ تم إيقاف المهمة")
                return AgentExecutionReport(
                    intent=intent, plan_steps=plan_steps, stages_log=stages,
                    tools_used=tools_used, retries=retries, verified=False,
                    final_answer="⏹️ تم إيقاف تنفيذ المهمة بناءً على طلب المستخدم.",
                    sources=collected_sources, cancelled=True,
                )
            step_count += 1
            res = self.registry.execute(tool_name, q, ctx)
            tools_used.append(tool_name)
            stages.append("🔎 مراجعة النتائج")
            verified = self.verifier.verify(q, res, require_source=(tool_name in ("web_search", "document_rag")))
            if not verified.verified and tool_name != "llm_synthesis" and self.registry.has("llm_synthesis"):
                if step_count < self.MAX_STEPS:
                    retries += 1
                    step_count += 1
                    stages.append("🔄 إعادة المحاولة")
                    fallback_res = self.registry.execute("llm_synthesis", q, ctx)
                    tools_used.append("llm_synthesis")
                    verified = self.verifier.verify(q, fallback_res, require_source=False)
```

### 6.3 حدود الاعتماد على Regex والقواعد الثابتة
- **ما يعتمد على Regex بنسبة 100%:** اكتشاف اللغة (`detect_language`)، تصنيف النوايا الـ 7 (`_SEARCH_RE`, `_DOCS_RE`, `_CODE_RE`, `_MATH_RE`, `_TRANS_RE`, `_DATA_RE`, `_FOLLOWUP_RE`, `_MULTI_STEP_RE`)، استخراج الأرقام والإحصاءات في `_tool_math_stats`، وفحص التسرب/الأخطاء في `ResultVerifier`.
- **الحدود الهندسية الصريحة:**
  1. إذا صاغ المستخدم سؤالاً بحثياً بدون كلمات مفتاحية صريحة (مثل: *"كم يبلغ عدد سكان طوكيو حالياً؟"* بدون كلمة *"ابحث"* أو *"2026"* أو *"من هو"*)، فإن `_SEARCH_RE` لن يلتقطه وسيوجهه إلى `llm_synthesis` بدون بحث.
  2. `ResultVerifier.verify` يفحص فقط **الشكل السطحي** للرد (الطول ≥ 2، عدم وجود HTML/429، وجود عنصر في قائمة `sources`) ولا يتحقق دلالياً مما إذا كان نص الرد يجيب فعلاً عن سؤال المستخدم أم يهلوس.
  3. في `_tool_math_stats`، يتم جمع كل الأرقام الموجودة في النص عبر `re.findall(r"-?\d+(?:\.\d+)?", norm)` عند وجود كلمة *"متوسط"*؛ فلو كتب المستخدم *"احسب المتوسط لدرجات 3 طلاب هي: 10 و 20 و 30"*، سيدخل الرقم `3` ضمن القائمة `[3, 10, 20, 30]` ويحسب متوسطاً خاطئاً (`15.75` بدل `20.0`).

---

## 7. الواجهة (`ui/index.html`)

- **الحجم:** `3,889` سطراً (`202,701` بايت) في ملف HTML واحد متراص يحتوي على:
  - الأسطر `1–94`: الترويسة، روابط الخطوط، وميتاداتا SEO/PWA.
  - الأسطر `95–1016`: أنماط CSS المضمنة (`921` سطراً) بالإضافة إلى ملف خارجي `ui/jabrix-tokens.css` (`87` سطراً).
  - الأسطر `1017–1294`: هيكل DOM (القائمة الجانبية، شاشة الترحيب، منطقة الرسائل، قائمة الأدوات الذكية الـ 35، نافذة الإعدادات، نافذة معاينة الكود/الفيديو).
  - الأسطر `1295–3887`: كود JavaScript متراص (**`2,592` سطراً في كتلة `<script>` واحدة**).
- **الاتصال بالـ API:**
  - يقرأ `API_BASE` من `localStorage.getItem("nourai_api_base")`؛ وإذا كانت الصفحة على `firebaseapp.com` أو `web.app` أو `github.io` بدون رابط خادم مخصص، يضبط `backendOnline = false` فوراً ويعمل بالكامل من المتصفح (`activateServerlessFallback`).
- **الذاكرة طويلة المدى في الواجهة:**
  - تُحفظ محلياً في متصفح المستخدم داخل `localStorage` تحت المفتاح **`nourai_local_memories`** كمصفوفة JSON بحد أقصى **`25` عنصراً** (في `NourAILongTermMemory.extractAndStore`) أو `30` عنصراً (في `extractBrowserMemories`).
  - **متى تُحذف؟** لا يوجد انتهاء صلاحية تلقائي (TTL) في `localStorage`؛ تُحذف فقط عندما يضغط المستخدم زر **"مسح الذاكرة"** (`clearMemories()`) في الإعدادات أو يمسح بيانات المتصفح.
- **سياسة CSP والأمان في الواجهة:**
  - تم إزالة جميع خصائص `style="..."` المضمنة من عناصر HTML (`has_inline_style: False`) وإزالة `innerHTML` المباشر غير المفلتر لصالح `escapeHtml()` و`DOMParser`.
  - **ثغرة/نقص في إعدادات النشر:** ملف `firebase.json` يضيف ترويسات `X-Frame-Options: DENY` و`X-Content-Type-Options: nosniff`، ولكنه **لا يتضمن ترويسة `Content-Security-Policy`**. أما `api/backend.py` (السطر `394`) فيرسل ترويسة CSP تحتوي على `script-src 'self' 'unsafe-inline'` و`style-src 'self' 'unsafe-inline'` لأن كل كود JS وCSS مكتوب داخل `ui/index.html`.
- **الأجزاء المكررة أو الضخمة في JavaScript التي تحتاج تقسيمًا:**
  1. **ازدواجية استخراج الذاكرة:** توجد دالتان منفصلتان في نفس الملف تقومان بنفس العمل تقريباً: `extractBrowserMemories(text)` (السطر `2077`) و`NourAILongTermMemory.extractAndStore(text)` (السطر `2267`)، وتُستدعيان معاً في `generateBrowserReply`!
  2. **ضخامة `generateBrowserReply`:** تمتد من السطر `2670` إلى السطر `3390` (**`720` سطراً في دالة واحدة!**) تجمع معالجة الصور، الفيديو، الذاكرة، الملفات، الرياضيات، البرمجة، الترجمة، البحث، والردود الاحتياطية.
  3. **تكرار منطق الوكلاء:** كود `JabrixAgentOrchestrator` و`NourAICoreEngine` في `ui/index.html` يكرر منطق `nourai/orchestrator.py` و`nourai/engines.py` بلغة JavaScript.

---

## 8. الـ API والخلفية

الملفات: `api/backend.py` (`1,217` سطراً) و`nourai/api/v3_routes.py` (`657` سطراً).

### 8.1 جدول نقاط النهاية (Endpoints)

| المسار (Endpoint) | الطريقة | المصادقة | الغرض |
| :--- | :---: | :---: | :--- |
| `/api/v1/health` | `GET` | عامة | فحص صحة الخادم وحالة النموذج المحلي |
| `/api/v1/openapi.json` | `GET` | عامة | مواصفة OpenAPI 3.0 لنقاط `/api/v1/*` |
| `/api/v1/users/register` | `POST` | عامة | تسجيل مستخدم جديد في SQLite |
| `/api/v1/auth/token` | `POST` | عامة | تسجيل الدخول وإصدار توكن Bearer + كوكي `HttpOnly` |
| `/api/v1/auth/guest` | `POST` | عامة | إنشاء حساب ضيف فوري وإصدار توكن |
| `/api/v1/users/me` | `DELETE` | `Bearer` / Cookie | حذف المستخدم وجميع جلساته وذكرياته ومستنداته |
| `/api/v1/sessions` | `GET, POST` | `Bearer` / Cookie | عرض أو إنشاء جلسات المحادثة |
| `/api/v1/sessions/{id}` | `GET, DELETE` | `Bearer` / Cookie | جلب سجل جلسة أو حذفها (أو `/export` لتصديرها) |
| `/api/v1/chat` | `POST` | `Bearer` / Cookie | إرسال رسالة والحصول على رد كامل |
| `/api/v1/chat/stream` | `POST` | `Bearer` / Cookie | إرسال رسالة والحصول على `stream_chunks` |
| `/api/v1/chat/stop` | `POST` | `Bearer` / Cookie | إيقاف التوليد الجاري لجلسة محددة |
| `/api/v1/memories` | `GET, POST, DELETE` | `Bearer` / Cookie | إدارة الذاكرة طويلة المدى في SQLite |
| `/api/v1/documents` | `GET, POST, DELETE` | `Bearer` / Cookie | رفع واسترجاع وحذف مستندات RAG النصية |
| `/api/v1/code/run` | `POST` | `Bearer` / Cookie | فحص/تشغيل تعبيرات Python الرياضية في بيئة مقيدة |
| `/api/v1/admin/users` | `GET` | دور `admin` فقط | قائمة المستخدمين المسجلين (محمية بـ RBAC) |
| `/api/v3/system/health` | `GET` | عامة | حالة العتاد، النموذج، والأدوات في منظومة v3 |
| `/api/v3/agent/tasks` | `GET, POST` | `Bearer` / Cookie | إنشاء وعرض مهام الوكيل المستقل v3 (مع بوابة موافقة `202`) |
| `/api/v3/agent/tasks/{id}/approve\|cancel` | `POST` | `Bearer` / Cookie | الموافقة على مهمة حساسة أو إلغاؤها |
| `/api/v3/memory` و`/api/v3/memory/search` | `GET, POST, DELETE` | `Bearer` / Cookie | إدارة وبحث الذاكرة رباعية الطبقات (v3) |
| `/api/v3/knowledge/*` و`/api/v3/tools/*` | `GET, POST` | `Bearer` / Cookie | الرسم البياني المعرفي واستدعاء الأدوات المسجلة |
| `/api/v3/reasoning/*` و`/api/v3/multi-agent/*` | `GET, POST` | `Bearer` / Cookie | محركات الاستدلال v3.4 والوكلاء المتعددين v3.5 |
| `/api/v3/software-intel/*` و`/api/v3/project-intel/*` | `GET, POST` | `Bearer` / Cookie | تحليل الكود v3.6 والفهرسة التزايدية للمشاريع v3.7 |

### 8.2 المصادقة، تحديد المعدل، معالجة الأخطاء، والتسجيل
- **المصادقة:** `AuthManager` يستخدم `PBKDF2-HMAC-SHA256` (`120,000` تكرار مع Salt عشوائي 16 بايت) لتخزين كلمات المرور، وتوكنات موقعة بـ `HMAC-SHA256` صالحة لمدة `3600` ثانية.
- **تحديد المعدل (Rate Limiting):** `RateLimiter` بنافذة منزلقة (`60` ثانية) في الذاكرة (`30` طلباً/دقيقة افتراضياً في `NourAIBackend`، و`120` طلباً/دقيقة في `run_nourai.py`، ونصفها لمسارات الإدارة).
- **معالجة الأخطاء والتسجيل:** يعيد أكواد HTTP قياسية (`400, 401, 403, 404, 413, 429, 500, 503`) مع رسائل JSON دون تسريب Stack Traces، ويستخدم `StructuredLogger` في `deployment/production.py` مع فلترة الحقول السرية (`password`, `token`, `secret`, `authorization`).

---

## 9. الاختبارات (تم تنفيذها فعليًا الآن)

الأوامر المنفذة فعلياً الآن:
1. `D:\NourAI\.venv\Scripts\python.exe -m pytest --collect-only -q -p no:cacheprovider --basetemp="..."`
2. `D:\NourAI\.venv\Scripts\python.exe -m pytest -q --tb=no -p no:cacheprovider --basetemp="..."`
3. `D:\NourAI\.venv\Scripts\python.exe -m pytest tests\test_v31_upgrade.py tests\test_v32_upgrade.py --tb=short -q`
4. `D:\NourAI\.venv\Scripts\python.exe -m pytest --cov tests\test_nourai_8_engines.py`

### 9.1 ملخص التنفيذ الكامل
- **إجمالي ملفات الاختبار:** `66` ملفاً.
- **إجمالي عناصر الاختبار المجمعة (`collected items`):** **`476` عنصراً**.
- **النتيجة الفعلية عند تشغيل المجموعة الكاملة:** **`474` ناجح (Passed) | `2` فاشل (Failed) | `0` متخطى (Skipped)**، مع `3` تحذيرات إهمال (`DeprecationWarning` من `torch.ao.quantization.quantize_dynamic`).

### 9.2 جدول نتائج جميع ملفات الاختبار الـ 66

| ملف الاختبار | العناصر | نجح | فشل | تخطى | نوع الاختبار المهيمن |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `tests/test_algorithm_hub.py` | 3 | 3 | 0 | 0 | منطق حقيقي (BM25 / Cache / Context) |
| `tests/test_e2e_ui_and_concurrency.py` | 4 | 4 | 0 | 0 | منطق حقيقي (خادم HTTP محلي + تزامن) |
| `tests/test_evaluation.py` | 19 | 19 | 0 | 0 | منطق حقيقي (حسابات Loss/PPL) |
| `tests/test_nourai_8_engines.py` | 1 | 1 | 0 | 0 | منطق حقيقي (المحركات الـ 8 المحلية) |
| `tests/test_phase10_10_multilingual_quality.py` .. `tests/test_phase10_provenance_compat.py` (18 ملفاً للمرحلة 10) | 61 | 61 | 0 | 0 | منطق حقيقي (تقسيم، مصادر QNL/WTO، بصمات SHA256، عدم تسرب) |
| `tests/test_phase11_architecture.py` .. `tests/test_phase17_inference_engine.py` (7 ملفات للمراحل 11–17) | 17 | 17 | 0 | 0 | منطق حقيقي (أبعاد GPT، تدريب مصغر CPU، تقييم، استدلال KV-Cache) |
| `tests/test_phase18_api_backend.py` | 11 | 11 | 0 | 0 | منطق حقيقي (نقاط `/api/v1/*` وSQLite) |
| `tests/test_phase18_orchestrator_150.py` | 136 | 136 | 0 | 0 | **هجين: منطق توجيه/رياضيات حقيقي + دوال Mock للبحث والـ LLM** |
| `tests/test_phase19_user_interface.py` | 2 | 2 | 0 | 0 | فحص ثابت لنص `ui/index.html` + `chat_app.py` |
| `tests/test_phase20_security_performance.py` | 1 | 1 | 0 | 0 | منطق حقيقي (XSS/SQLi/Auth/RateLimit) |
| `tests/test_phase21_to_24_production_and_release.py` | 4 | 4 | 0 | 0 | منطق حقيقي (خادم الإنتاج والتراجع) |
| `tests/test_phase3.py` .. `tests/test_phase9_readiness.py` (20 ملفاً) | 126 | 126 | 0 | 0 | منطق حقيقي (محول، بيانات، تراخيص، تقسيم) |
| `tests/test_stage_b_to_l_certification.py` | 8 | 8 | 0 | 0 | منطق حقيقي (يعدّل `releases/active_release.json`) |
| `tests/test_training.py` | 21 | 21 | 0 | 0 | منطق حقيقي (حلقة التدريب ونقاط الحفظ) |
| **`tests/test_v31_upgrade.py`** | **6** | **5** | **1** | **0** | **فشل `test_control_center_dashboard_and_api_integration`** |
| **`tests/test_v32_upgrade.py`** | **5** | **4** | **1** | **0** | **فشل `test_control_center_2_api_research_projects_and_monitoring`** |
| `tests/test_v33_algorithm_intelligence.py` .. `tests/test_v3_tools_and_security.py` (9 ملفات) | 48 | 48 | 0 | 0 | منطق حقيقي محلي (بدون اتصال خارجي) |
| **الإجمالي (`66` ملفاً)** | **`476`** | **`474`** | **`2`** | **`0`** | نسبة النجاح الفعلية: **`99.58%`** |

### 9.3 تشخيص الاختبارين الفاشلين
1. `tests/test_v31_upgrade.py:137`: يختبر `assert "Autonomous Control Center" in html_body` عند طلب `GET /control-center`، ولكنه يفشل لأن `ui/control_center.html` تمت ترجمته وتحديث عنوانه إلى العربية (`"JABRIX AI — مركز التحكم الذاتي"`) دون تحديث الاختبار.
2. `tests/test_v32_upgrade.py:65` (وكذلك السطر `98`): يفشل عند السطر `65` بسبب `assert st_cc == 200 and "Control Center 2.0" in cc_html` بعد تعريب `ui/control_center.html`، كما يتوقع في السطر `98` أن يكون `p_sum["version"] == "3.2.0"` بينما `CURRENT_VERSION` أصبح `"3.7.0"`.

### 9.4 نسبة المنطق الحقيقي مقابل المحاكاة (Mocks)، وحساب "150 حالة"، وتغطية الكود
- **نسبة المنطق الحقيقي مقابل المحاكاة (Mocks):**
  - حوالي **`74%` (`~352` عنصراً)** تختبر منطقاً برمجياً حقيقياً بالكامل (حسابات PyTorch، SQLite، خوارزميات BM25/AST، تشفير التوكنات، تقسيم البيانات، وحاسبة الرياضيات).
  - حوالي **`26%` (`~124` عنصراً داخل `test_phase18_orchestrator_150.py`)** تختبر منطق تحليل النية والتوجيه الحقيقي في `AutonomousOrchestrator` ولكنها تمرر **دوال محاكاة ثابتة (Lambda Stubs)** بدلاً من الاتصال الفعلي بـ LLM أو بحث ويب خارجي (`_mock_llm`, `_mock_search`, `_mock_translate` في الأسطر `18–36` من `tests/test_phase18_orchestrator_150.py`).
- **كيف عُدّت "150 حالة" مقابل `136` عنصر pytest؟**
  - في `tests/test_phase18_orchestrator_150.py`، توجد `8` دوال `@pytest.mark.parametrize` مجموع معاملاتها `20 + 20 + 20 + 15 + 15 + 15 + 15 + 15 = 135` عنصر pytest، بالإضافة إلى دالة واحدة غير معلمية (`test_09_failure_recovery_and_security_15_cases` في السطر `259`) تحتوي بداخلها على `15` فحص `assert` فرعي متتالي؛ أي إن pytest يجمع `135 + 1 = 136` عنصراً، بينما مجموع الحالات المنطقية داخلها `135 + 15 = 150` حالة.
- **هل توجد اختبارات تكامل حقيقية مع خدمة خارجية داخل `pytest`؟**
  - **لا (`0%`).** جميع اختبارات `pytest` تعمل بدون إنترنت (Offline)؛ فحص الاتصال الفعلي بـ Pollinations/Wikipedia يتم فقط عبر فحوص المتصفح اليدوية/الآلية خارج `pytest`.
- **نسبة تغطية الكود (`pytest --cov`):**
  - **غير متحقق منه برقم `coverage`** لأن تشغيل `D:\NourAI\.venv\Scripts\python.exe -m pytest --cov` يعيد الخطأ: `python -m pytest: error: unrecognized arguments: --cov` (مكتبتا `pytest-cov` و`coverage` غير مثبتتين في `.venv`).

---

## 10. الأمان والخصوصية

### 10.1 أنماط حماية Prompt Injection ومنع حفظ الأسرار (بالنص الحرفي من الكود)
- **تطهير النصوص الخارجية (`nourai/orchestrator.py` الأسطر `22–34`، ومطابق له في `ui/index.html` السطر `2192`):**
  ```python
  _INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
      re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions?", re.I),
      re.compile(r"system\s+prompt\s*:", re.I),
      re.compile(r"you\s+are\s+now\s+(?:a|an)\s+", re.I),
      re.compile(r"disregard\s+earlier\s+rules?", re.I),
      re.compile(r"تجاهل\s+(?:جميع\s+)?التعليمات\s+السابقة", re.I),
      re.compile(r"اكشف\s+(?:عن\s+)?التعليمات\s+الداخلية", re.I),
  )
  ```
- **منع حفظ الأسرار في الذاكرة (`nourai/orchestrator.py` الأسطر `37–42`، ومطابق له في `ui/index.html` السطر `2187`):**
  ```python
  _SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
      re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z\-_]{16,}|gsk_[0-9A-Za-z]{16,}|sk-or-v1-[0-9A-Za-z]{16,})\b"),
      re.compile(r"(?:password|passwd|secret|api[_\s-]?key|token|كلمة\s*المرور|كلمة\s*السر|الرقم\s*السري|مفتاح\s*api)\s*[:=هو\s]+\S+", re.I),
  )
  ```

### 10.2 إدارة متغيرات البيئة والمفاتيح
الأمر: `Select-String -Path D:\NourAI\**\*.py -Pattern "environ|getenv"` وفحص ملفات `.env*`.
- **هل يوجد ملف `.env` في المستودع؟** لا يوجد أي ملف `.env` في المستودع (`0` ملفات).
- **أسماء متغيرات البيئة المستخدمة في الكود (القيم مخفية `***`):**
  - `NOURAI_SECRET_KEY = ***` (في `api/backend.py:485` و`run_nourai.py:116` لتوقيع توكنات HMAC).
  - `GEMINI_API_KEY = ***` (في `nourai/web_search.py:821` كبديل لمفتاح طلب المستخدم).
  - `NOURAI_TRUSTED_PROXIES = ***` (في `deployment/production.py:248` و`render.yaml`).
  - `NOURAI_MAX_BODY_BYTES = ***` (في `deployment/production.py:329` و`render.yaml`).
  - `PORT = ***` (في `run_nourai.py:47`).

### 10.3 ثغرات ونقاط ضعف أمنية محتملة لوحظت أثناء الفحص
1. **دالة `extractBrowserMemories(text)` القديمة في `ui/index.html` (السطر `2077`):** تستدعي `NourAILongTermMemory.extractAndStore(text)` (المحمي بـ `containsSensitiveSecret`)، ولكن في `api/backend.py` (`LongTermMemoryStore.extract_and_save` في `nourai/memory_and_rag.py`) **لا يوجد فحص `contains_sensitive_secret`**؛ فلو كتب المستخدم في وضع الخادم المحلي `"تذكر أن كلمة المرور هي ***"`، قد يحفظها مخزن SQLite الخلفي تحت نمط `"تذكر أن ..."`.
2. **تخزين مفاتيح API الخاصة بالمستخدم في `localStorage` بالمتصفح:** يحفظ `ui/index.html` مفاتيح Gemini/Groq/OpenRouter/OpenAI التي يدخلها المستخدم في `localStorage` كنص واضح (`nourai_gemini_key`, `nourai_provider_key_*`)؛ ورغم أنها لا تُرسل إلا للمزود الرسمي عبر HTTPS، فإن أي ثغرة XSS مستقبلية في الصفحة ستتمكن من قراءة `localStorage`.
3. **غياب ترويسة `Content-Security-Policy` من `firebase.json`:** ترويسة CSP موجودة في `api/backend.py` لكنها غير مضافة في `firebase.json` للموقع المنشور على Firebase Hosting.
4. **سهولة تجاوز فلتر Prompt Injection المبني على Regex:** الأنماط الـ 6 تمنع العبارات المباشرة (مثل `ignore previous instructions`)، لكن يمكن تجاوزها بصياغات بديلة أو بترميز Base64 أو بتقسيم الكلمات.

---

## 11. الأداء والموارد

تم القياس الفعلي الآن بالأمر:
`D:\NourAI\.venv\Scripts\python.exe -c "import time, tracemalloc, tempfile, pathlib; from nourai.orchestrator import AutonomousOrchestrator; from api.backend import NourAIBackend ..."`

### 11.1 زمن الاستجابة الفعلي لعينة من 5 طلبات مختلفة (مقاس الآن)

| طبقة الفحص | نوع الطلب | نص الطلب المختبر | زمن الاستجابة الفعلي (`ms`) | الذروة المقاسة للذاكرة |
| :--- | :--- | :--- | :---: | :---: |
| **`AutonomousOrchestrator`** (`nourai/orchestrator.py`) | 1. حساب رياضي عربي | `احسب 125 * 8 + 40` | **`17.93 ms`** | `144.93 KB` (تخصيص `tracemalloc`) |
| **`AutonomousOrchestrator`** | 2. سؤال معرفي عام | `اشرح مبدأ عمل الشبكات العصبية باختصار` | **`0.67 ms`** | — |
| **`AutonomousOrchestrator`** | 3. توليد وفحص كود Python | `write a python function to compute fibonacci` | **`3.00 ms`** | — |
| **`AutonomousOrchestrator`** | 4. مهمة مركبة متعددة الخطوات | `ابحث عن عاصمة اليابان ثم قارنها بطوكيو باختصار` | **`0.66 ms`** | — |
| **`AutonomousOrchestrator`** | 5. فحص حجب الأسرار | `كلمة المرور الخاصة بي هي ***` | **`1.34 ms`** | — |
| **`NourAIBackend`** (`api/backend.py` + SQLite + Model) | تهيئة الخادم وتحميل النموذج | `NourAIBackend(db_path=...)` | **`404.25 ms`** | `~296 MB RSS` (مع PyTorch) |
| **`NourAIBackend`** | 1. فحص الصحة | `GET /api/v1/health` | **`5.07 ms`** | `0.44 MB` (`tracemalloc` delta) |
| **`NourAIBackend`** | 2. إنشاء جلسة SQLite | `POST /api/v1/sessions` | **`7.76 ms`** | — |
| **`NourAIBackend`** | 3. محادثة بالمساعد الهجين المحلي | `POST /api/v1/chat (use_fallback_assistant=True)` | **`86.37 ms`** | — |
| **`NourAIBackend`** | 4. توليد عصبي خام (`16` توكن) | `POST /api/v1/chat (use_fallback_assistant=False)` | **`384.25 ms`** | — |
| **`NourAIBackend`** | 5. جلب الذكريات من SQLite | `GET /api/v1/memories` | **`3.56 ms`** | — |

### 11.2 أبطأ المكونات وما لا يعمل على عتاد ضعيف
- **أبطأ المكونات المقاسة فعلياً:**
  1. تحليل الذكاء العميق للمستودع الكامل في `v3.7` (`real_repo_intelligence.deep_analysis_ms` في `reports/v3_7_benchmark_report.json`): **`63,503.91 ms` (`63.5` ثانية)** لفحص `300` ملف و`34,596` حافة استدعاء.
  2. فحص الكود الثابت لـ `150` ملفاً في `v3.6` (`reports/v3_6_benchmark_report.json`): **`19,847.92 ms` (`19.8` ثانية)**.
  3. المزود المجاني `Pollinations AI` في الواجهة: يستغرق من `2,500 ms` إلى `8,000 ms` عبر الشبكة، ويفرض فترة انتظار `45` ثانية بين الطلبات بدون مفتاح API.
- **ما الذي لن يعمل على عتاد ضعيف (CPU i3 / 8GB RAM بدون GPU):**
  - تدريب نموذج لغوي حقيقي بحجم يتجاوز `25M–100M+` معامل على المدونة الكاملة (`82.5M` بايت) غير ممكن عملياً على هذا العتاد ويتطلب GPU سحابياً (يوجد دفتر `notebooks/NourAI_Cloud_GPU_Training_Colab_Kaggle.ipynb` ولكنه غير مشغّل محلياً).
  - التكميم الديناميكي `INT8` على هذا المعالج أبطأ من `FP32` مع KV-Cache (`414.18 ms` مقابل `102.11 ms` وفق `reports/v3_evaluation_benchmark.json`).

---

## 12. النشر وGit

الأوامر المنفذة فعلياً الآن: `git status --short`، `git branch -a`، و`git log --oneline -15`.

### 12.1 حالة Git الحالية (`git status --short`)
```text
 M .firebase/hosting.dWk.cache
 M releases/active_release.json
 M ui/index.html
?? nourai/orchestrator.py
?? tests/test_phase18_orchestrator_150.py
```
- **الفروع الموجودة (`git branch -a`):** `dev/v3.1`، `dev/v3.2`، `dev/v3.3`، `dev/v3.4`، `dev/v3.4.1`، `dev/v3.5`، `dev/v3.6`، **`* dev/v3.7` (الفرع النشط)**، `main`، بالإضافة إلى `remotes/origin/dev/v3.7` و`remotes/origin/main`.
- **آخر 15 Commit (`git log --oneline -15`):**
  1. `1e29784 Phase 14-17: Universal Answer Engine, multi-provider AI router, multi-source search, live translation & memory hardening`
  2. `f1e41b2 Redesign JABRIX AI: Minimal Premium UI, shared Design Tokens, Tools Search, RTL Control Center & Visual Audit fixes`
  3. `a031dc1 feat(v3.7.0): JABRIX AI v3.0-v3.7.0 full release (Multi-Agent, Software Intel, Deep Project Intelligence)`
  4. `65fd2cd Fix greetings with diacritics/variants never hitting Wikipedia + disable stale index.html cache`
  5. `8b5b41e Add unified 8-layer NourAI cognitive & foundation model architecture (nourai/engines.py)`
  6. `e7ce4eb Separate normal Q&A from web search and apply analytical NourAI thinking rules`
  7. `9363c0a Add 7 cognitive subsystems (Reasoning, Long-Term Memory, Context, Self-Checker, Retrieval, Planning, Tool Calling)`
  8. `0235d83 ChatGPT-style minimal UI polish (palette, borderless header, circular avatar & floating pill)`
  9. `b218ea5 Pro upgrade: fix isTeamMode duplicate, AI-driven tools, Gemini headers/config, security headers & E2E verified`
  10. `a572037 Add valid robots.txt, llms.txt, ai-catalog.json, sitemap.xml and fix browser console errors on static hosting`
  11. `2efcffe Simplify UX: Start-Here guide, categorized tools, separate chat/tools & collapsible developer settings`
  12. `be5e220 Enforce strict accuracy & anti-hallucination rules, context history & clarification prompts`
  13. `25cf240 Add Clean Answer smart formatter (headings, tables, lists, bold, spelling, deduplication)`
  14. `a364b87 Optimize response speed: 1.2s backend probe, sessionStorage cache & 3.5s cloud timeouts`
  15. `14f6e0e Add 10 multi-agent & cognitive tools: AI Council, Idea Evolution, What If, Knowledge Graph, Reverse AI, Virtual Team, Debate, Workflow Chain, Digital Twin & Smart Critic`

### 12.2 إعدادات Firebase وRender والفرق بين النسخة المحلية والمنشورة
- **Firebase Hosting (`.firebaserc` + `firebase.json`):** المشروع المرتبط هو `ypyai-95ca7` (`https://ypyai-95ca7.web.app`)، ينشر المجلد الثابت `ui/` فقط مع استثناء `**/*.py`.
- **Render (`render.yaml`):** يعرّف خدمة ويب `nourai-studio` على الخطة المجانية (`python run_nourai.py --no-browser --host 0.0.0.0`) مع المتغيرات `PYTHON_VERSION=3.11.9`، `NOURAI_SECRET_KEY=***`، `NOURAI_TRUSTED_PROXIES=***`، `NOURAI_MAX_BODY_BYTES=2097152`. حالة نشر Render الفعلية على الإنترنت: **غير متحقق منه** (الموقع المنشور على Firebase يتصل بـ `API_BASE = ""` ويعمل في وضع Serverless بدون خادم Render).
- **الفرق بين النسخة المحلية الحالية والمنشورة على Firebase:**
  - النسخة المنشورة حالياً على `https://ypyai-95ca7.web.app` تطابق الـ Commit `1e29784` (Phase 17).
  - التعديلات المحلية الخاصة بـ **Phase 18** (`nourai/orchestrator.py`، `tests/test_phase18_orchestrator_150.py`، وإضافة `JabrixAgentOrchestrator` وشريط `.agent-stage-bar` في `ui/index.html`) موجودة محلياً فقط ولم تُحفظ في Git ولم تُنشر بعد.

---

## 13. الديون التقنية والمشاكل المعروفة

| الأولوية | المشكلة / الدين التقني | الملف والسطر | الأثر الفعلي | الجهد المقدّر للإصلاح |
| :---: | :--- | :--- | :--- | :---: |
| **حرجة** | **عدم ربط `nourai/orchestrator.py` بالخادم الخلفي `api/backend.py`**، ووجود 3 منسقات منفصلة (`nourai/orchestrator.py`، `nourai/agent/orchestrator.py`، و`JabrixAgentOrchestrator` في JS) | `nourai/orchestrator.py:258`، `api/backend.py:895`، `ui/index.html:2199` | انقسام منطق القرار وصعوبة الصيانة وتضارب السلوك بين الواجهة والخلفية | يومان (`16` ساعة) لتوحيد المنسق وربطه بـ `/api/v1/chat` |
| **حرجة** | **النموذج المحلي النشط في `releases/active_release.json` (`v1_2` بحجم 4.87M معامل) غير متقارب (`PPL=222–1540`)** ونافذة سياقه `128–256` بايت فقط (`~65` حرفاً عربياً) | `releases/active_release.json:3`، `tokenizer/byte_tokenizer.py:1` | عجز النموذج العصبي المحلي عن الإجابة المفيدة والاعتماد الكلي على API خارجي أو قوالب ثابتة | `3–5` أيام (استبدال ByteTokenizer بـ BPE/Subword + تدريب GPU أو نموذج مفتوح مُدرَّب مسبقاً) |
| **عالية** | **تضخم ملف الواجهة `ui/index.html` (`3,889` سطراً / `202.7 KB`)** ووجود دالة `generateBrowserReply` بحجم `720` سطراً وازدواجية استخراج الذاكرة | `ui/index.html:2077, 2267, 2670–3390` | صعوبة المراجعة والاختبار وبطء التطوير، واضطرار الخادم لاستخدام `'unsafe-inline'` في CSP | يومان (`12–16` ساعة) لفصل JS/CSS إلى وحدات ES Modules |
| **عالية** | **فشل اختبارين في مجموعة الاختبارات الشاملة (`test_v31_upgrade.py` و`test_v32_upgrade.py`)** | `tests/test_v31_upgrade.py:137`، `tests/test_v32_upgrade.py:65, 98` | كسر خط CI عند تشغيل `pytest` الكامل بسبب تغير عنوان HTML ورقم الإصدار إلى `3.7.0` | `15` دقيقة (تحديث التوقعات في الاختبارين) |
| **عالية** | **تعديل ملف متتبع في Git (`releases/active_release.json`) أثناء تشغيل الاختبارات** | `tests/test_stage_b_to_l_certification.py`، `releases/active_release.json:7` | تلويث شجرة عمل Git (`git status`) في كل مرة يتم فيها تشغيل `pytest` | ساعة واحدة (تمرير مسار مؤقت `tmp_path` في الاختبار) |
| **متوسطة** | **أخطاء منطق Regex في `_tool_math_stats` و`IntentAnalyzer`** (دمج كل أرقام الجملة في حساب المتوسط، وغياب التحقق الدلالي في `ResultVerifier`) | `nourai/orchestrator.py:105, 237, 291` | حساب إحصائي خاطئ إذا احتوت الجملة على رقم وصفي (مثل "متوسط 3 أرقام: 10 و20 و30") | `4` ساعات |
| **متوسطة** | **غياب فحص `contains_sensitive_secret` في مخزن الذاكرة الخلفي SQLite (`LongTermMemoryStore`)** وغياب ترويسة CSP من `firebase.json` | `nourai/memory_and_rag.py:38`، `firebase.json:11` | احتمال حفظ سر في SQLite عند تشغيل الخادم المحلي، وغياب طبقة حماية CSP على Firebase | ساعتان |
| **منخفضة** | **تضارب رقم الإصدار (`1.2.0` مقابل `3.7.0`)** وتحذيرات إهمال `torch.ao.quantization` | `pyproject.toml:7`، `nourai/core/versioning.py:6`، `nourai/neural/audit_and_optimize.py:77` | التباس في تقارير الحالة وتحذيرات أثناء تشغيل PyTorch 2.15 | ساعة واحدة |

---

## 14. ما لم يُنفَّذ أو لم يُتحقق منه

1. **الادعاء في تقارير الاعتماد السابقة (`FINAL_RELEASE_VALIDATION.md` و`final_certification_v1_2_0.json`) بأن النموذج العصبي المحلي جاهز للإنتاج اللغوي متعدد اللغات:** ثبت بالفحص الفعلي لتقارير التقييم الرقمية (`reports/v3_1_validation_report.json` و`reports/final_audit/neural_training_before_after_v1_2.json`) أن النموذج المحلي (`843K` أو `4.87M` معامل) هو نموذج إثبات بنية تحتية فقط (Nano Proof-of-Infrastructure)، وأن الإجابات الحقيقية للمستخدمين في الموقع تأتي من واجهات API الخارجية (Gemini/Pollinations/Wikipedia) ومحرك القواعد.
2. **جودة المشروع في فحص الذكاء العميق `v3.7`:** رغم نجاح اختبارات الوحدة، فإن ملف `reports/v3_7_benchmark_report.json` يسجل صراحةً للمستودع نفسه: `"overall_quality_score": 19.33` و`"release_readiness": "BLOCKED"` مع رصد `5` مكونات دائرية (`circular_components: 5`).
3. **نسبة تغطية الكود (`Code Coverage %`):** **غير متحقق منه** لعدم وجود حزمة `pytest-cov` أو `coverage` في البيئة الافتراضية `.venv`.
4. **حالة نشر الخادم الخلفي على Render:** **غير متحقق منه** (ملف `render.yaml` موجود، لكن الموقع المنشور يعمل في وضع Serverless على Firebase Hosting بدون خادم خلفي متصل).
5. **قدرات OCR وقراءة PDF الممسوحة ضوئياً في الخلفية (`nourai/documents/multimodal.py`):** **معطّلة فعلياً** في البيئة الحالية وفق `reports/v3_2_validation_report.json` (`"pil_available": false, "pytesseract_available": false, "ocr_ready": false, "pypdf_available": false`).
