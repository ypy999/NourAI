# خريطة المشروع وبنية الملفات الفعلية (`PROJECT_STRUCTURE.md`)

يوثق هذا التقرير البنية الفعلية الكاملة لمساحة العمل المفحوصة من الجذر (`C:\Users\info\.gemini\antigravity\worktrees\NourAI\project_forensic_audit`) شاملةً الملفات المخفية، الإعدادات، الاعتماديات، الفروع، وحالة كل مكوّن.

---

## 1. ملخص التقنيات والأدوات الفعلية في المستودع

| الفئة | الموجود فعلياً في المستودع | المطلوب في مواصفات JEBREX AI v1.3 | الحالة |
|---|---|---|---|
| **اللغات البرمجية** | Python (`3.11+`، شُغل على `3.15.2`)، HTML5، CSS3، Vanilla JS (ES2020) | TypeScript (Frontend & Backend)، SQL (PostgreSQL) | تضارب معماري (`CONFLICTING_DESIGN`) |
| **إطار الواجهة الأمامية** | ملف منفرد `ui/index.html` (`3,074` سطراً، بدون حزم أو مترجم) | Next.js App Router + TypeScript + Tailwind + shadcn/ui | غير منفذ (`NOT_IMPLEMENTED`) |
| **إطار الواجهة الخلفية** | `http.server.ThreadingHTTPServer` + موزع يدوي `NourAIBackend` | Node.js + Express + TypeScript + BFF | تضارب معماري (`CONFLICTING_DESIGN`) |
| **قاعدة البيانات** | `sqlite3` محلية (`WAL` mode) بدون مفاتيح أجنبية أو فهارس ثانوية | PostgreSQL HA + Migrations + PITR | تضارب معماري (`CONFLICTING_DESIGN`) |
| **الطوابير والتخزين المؤقت** | قواميس بايثون داخل الذاكرة العشوائية (`dict` + `threading.Lock`) | Redis + BullMQ + Transactional Outbox | غير منفذ (`NOT_IMPLEMENTED`) |
| **محرك الذكاء الاصطناعي** | PyTorch `GPT` محلي (`843K`–`25.6M` معامل) + استدعاءات `urlopen`/`fetch` مباشرة لـ Gemini وPollinations وWikipedia | طبقة تجريد مزودين + محولات قياسية + `AbortSignal` + حساب تكلفة وتوكنات | منفذ جزئياً مع عيوب (`PARTIALLY_IMPLEMENTED`) |
| **الحاويات والنشر** | `Dockerfile` (`python:3.11-slim`)، `firebase.json`، `render.yaml` | Docker متعدد المراحل + Docker Compose + Cloudflare + HTTPS/mTLS | منفذ جزئياً (`PARTIALLY_IMPLEMENTED`) |
| **CI/CD** | `.github/workflows/firebase-hosting-merge.yml` (نشر ثابت فقط بدون اختبارات) | فحص، بناء، اختبارات تكامل وأمان، ونشر مرحلي آمن | منفذ جزئياً / معيب (`PARTIALLY_IMPLEMENTED`) |

---

## 2. الملفات المخفية وملفات الجذر والإعدادات

| المسار | الحجم (بايت) | الوظيفة والارتباط بالنظام | الحالة والتنفيذ الفعلي |
|---|---:|---|---|
| `.git` | `56` | مؤشر `Git Worktree` يربط مساحة العمل بمستودع `NourAI` الرئيسي (`HEAD = 65fd2cd`) | حقيقي ويعمل؛ يكشف وجود 3 فروع غير مدمجة (`main`, `dev/v3.7`, `comprehensive_project_audit`) |
| `.gitignore` | `2,251` | استثناء البيئات الافتراضية، الأسرار (`.env*`, `*.key`, `*.pem`)، وبيانات `data/raw/` و`data/processed/*` باستثناء `v1_2_*` | حقيقي؛ لكن استثناء `data/processed/phase10_3/` تسبب بكسر `11` اختباراً عند الاستنساخ النظيف |
| `.firebaserc` | `53` | ربط Firebase Hosting بالمشروع `ypyai-95ca7` | إعداد حقيقي |
| `firebase.json` | `1,479` | إعداد استضافة المجلد `ui/` كواجهة ثابتة مع ترويسات `X-Frame-Options` وإعادة توجيه SPA | حقيقي؛ ينقصه `Content-Security-Policy` و`Strict-Transport-Security` |
| `.github/workflows/firebase-hosting-merge.yml` | `443` | نشر تلقائي لمجلد `ui/` على قناة `live` عند الدمج في `main` | حقيقي لكنه خطير: لا يشغّل `pytest` أو أي فحص أمني قبل النشر الحي |
| `Dockerfile` | `390` | حاوية `python:3.11-slim` لتشغيل `run_nourai.py` على المنفذ `7860` | حقيقي لكنه يفتقر إلى مستخدم غير جذري (`USER`) وملف `.dockerignore` |
| `render.yaml` | `340` | إعداد خدمة مجانية `nourai-studio` على منصة Render (`Python 3.11.9`) | إعداد حقيقي؛ بدون قرص دائم (`Persistent Disk`) فتمحى `SQLite` عند إعادة التشغيل |
| `pyproject.toml` | `486` | تعريف حزمة بايثون `nourai==1.2.0` وإعداد `pytest` | حقيقي (`torch>=2.2`, `numpy>=1.26`, `pytest>=8.0`) |
| `requirements.txt` / `requirements/base.txt` / `requirements/dev.txt` | `35` / `23` / `24` | قوائم اعتماديات بايثون غير مثبتة الإصدار الدقيق (بدون Lockfile) | حقيقية؛ لا يوجد ملف `requirements.lock` في الفرع الحالي |
| `run_nourai.py` | `5,975` | نقطة الدخول التفاعلية لتشغيل الخادم المحلي أو واجهة الطرفية (`--cli`) | تنفيذ حقيقي؛ يولّد ملف `.jwt_secret` نصي بجوار قاعدة البيانات |
| `README.md` | `5,437` | التوثيق الرئيسي لمشروع `NourAI v1.2.0` | حقيقي؛ يحتوي على مسارات `D:\NourAI` ثابتة وادعاءات خصوصية محلية تخالف إرسال البيانات إلى Pollinations |
| `LICENSE` | `1,084` | رخصة المشروع | ملف نصي حقيقي |
| `CHECKPOINT_FORMAT.md`, `HARDWARE_CAPABILITIES.md`, `TRAINING_ENGINE_GUIDE.md`, `PHASE_*.md` | متعددة | تقارير ووثائق مراحل تطوير النموذج اللغوي الأولية (`Phases 3–10.1`) | وثائق تاريخية تخص تطوير النموذج المحلي `NourAI` |

> **ملاحظة أمنية حول ملفات البيئة (`.env`):** لا توجد ملفات `.env` أو مفاتيح سرية مخزنة في شجرة المشروع الحالية، ولم يتم الكشف عن أي قيم سرية في هذا التقرير التزاماً بالقاعدة رقم 15.

---

## 3. خريطة المجلدات والملفات البرمجية بالتفصيل

### 3.1 مجلد الواجهة البرمجية (`api/`)
- `api/__init__.py` (`584` بايت): يصدر الفئات ودوال التدقيق للمرحلتين 18 و20.
- `api/backend.py` (`47,843` بايت / `1,050` سطراً): **تنفيذ حقيقي متضخم (God Class)** يجمع `UserManager`، `AuthManager`، `RateLimiter`، `SessionManager`، `build_openapi_spec`، `NourAIBackend`، ودالة التقرير `run_phase18_api_audit`. يعاني من ثغرتي `P0` خطيرتين: تصعيد الصلاحيات في `/api/v1/users/register` وتنفيذ أوامر النظام في `/api/v1/code/run`.
- `api/security_performance.py` (`9,894` بايت / `224` سطراً): أداة فحص ذاتي للمرحلة 20؛ تختبر حالات محدودة جداً ولا تغطي الثغرات الحقيقية.

### 3.2 مجلد الواجهة الأمامية (`ui/`)
- `ui/index.html` (`147,746` بايت / `3,074` سطراً): **تنفيذ حقيقي أحادي الملف** يضم التصميم، إدارة الجلسات، 25+ أداة ذكية، معالجة الصوت والصور وملفات PDF عبر CDN، واستدعاءات سحابية مباشرة للمتصفح. يحتوي على خطأ وقت تشغيل قاتل (`cleanAnswerFormat` غير معرّفة في السطر `2002`) وثغرة `XSS` عبر وسوم `<svg>` في السطر `1757`.
- `ui/chat_app.py` (`3,623` بايت): مساعد بايثون لقراءة `ui/index.html` وفحص وجود سلاسل نصية بداخله للمرحلة 19.
- `ui/ai-catalog.json` (`1,582` بايت)، `ui/llms.txt` (`1,131` بايت)، `ui/manifest.json` (`424` بايت)، `ui/robots.txt` (`89` بايت)، `ui/sitemap.xml` (`270` بايت)، `ui/icon.svg` (`301` بايت)، `ui/googleba5e2e501ed82fe6.html` (`53` بايت): ملفات تعريف وSEO ثابتة.

### 3.3 مجلد القدرات والبحث المعرفي (`nourai/`)
- `nourai/web_search.py` (`50,951` بايت / `1,033` سطراً): **تنفيذ حقيقي** يربط Wikipedia وGoogle News RSS وDuckDuckGo Instant وGemini وPollinations وأدوات التحويل والمخططات؛ يحتوي على ثغرة `SSRF` في `_maybe_read_and_summarize_url` (السطور `318–350`).
- `nourai/capabilities.py` (`31,568` بايت / `523` سطراً): **مساعد قاعدي قوالبي (Rule-Based)** يجيب عن أمثلة محددة مسبقاً (عواصم 4 دول، جمع وضرب أول رقمين، 3 جمل ترجمة ثابتة) + حساب مقاييس التقييم اللغوي.
- `nourai/memory_and_rag.py` (`15,151` بايت / `345` سطراً): **تنفيذ حقيقي** لاستخراج حقائق المستخدم بالـ Regex وتخزينها في `SQLite` (`prod_user_memories`) وتقطيع المستندات (`prod_rag_documents`, `prod_rag_chunks`).
- `nourai/engines.py` (`10,605` بايت / `268` سطراً): **كود غير متصل بالإنتاج (Dead Code)** يضم 8 فئات مصغرة (`NourAIPlatform`) لا يستوردها سوى ملف اختبار واحد (`tests/test_nourai_8_engines.py`).
- `nourai/__main__.py` (`587` بايت): مشغّل سطر أوامر بسيط.

### 3.4 مجلدات النموذج اللغوي والتدريب والتقييم (`tokenizer/`, `model/`, `inference/`, `datasets/`, `training/`, `evaluation/`, `configs/`)
- `tokenizer/byte_tokenizer.py` (`1,331` بايت): **تنفيذ حقيقي سليم 100%** لترميز UTF-8 غير الفاقد (`vocab_size=260`).
- `model/transformer.py` (`13,583` بايت)، `model/factory.py` (`1,209` بايت)، `model/architecture_audit.py` (`7,289` بايت): **تنفيذ PyTorch حقيقي وسليم رياضياً** لمعمارية `Pre-LN GPT` مع ربط الأوزان وقناع سببي صارم.
- `inference/engine.py` (`21,000` بايت): **تنفيذ حقيقي** للتوليد التدريجي واستراتيجيات المعاينة وقياس الأداء، لكن إشارة الإيقاف (`_stop_event`) مشتركة عالمياً بين جميع المستخدمين.
- `datasets/dataset.py` (`6,588` بايت)، `datasets/loader.py` (`1,423` بايت): **تنفيذ حقيقي** لمجموعة بيانات التوكنات المسندة إلى القرص (`uint16`) مع فهرس تتبع المصدر في `SQLite`.
- `training/trainer.py` (`12,983` بايت) وبقية ملفات `training/` (`13` ملفاً): **تنفيذ حقيقي ومختبر** لحلقة التدريب، تجميع وقص التدرجات، جدولة معدل التعلم، الإيقاف المبكر، واستئناف نقاط الحفظ.
- `evaluation/` (`6` ملفات): **تنفيذ حقيقي** لحساب `Loss` و`Perplexity` و`Bits/Byte` وفحص عدم تسرب البيانات.
- `configs/` (`15` ملفاً): فئة `ProjectConfig` محققة الصلاحية + ملفات JSON للمراحل `8–21` ومصادر البيانات.

### 3.5 مجلدات البيانات ونقاط الحفظ والإصدارات والنشر (`corpus/`, `data/`, `checkpoints/`, `releases/`, `deployment/`, `security/`, `scripts/`, `docs/`, `reports/`, `tests/`)
- `corpus/` (`21` ملف بايثون) و`data/` (`36` ملف بايثون + تقسيمات `v1_2_corpus` و`v1_2_sft`): **تنفيذ حقيقي غني** لتنظيف البيانات ومنع التكرار وتتبع التراخيص، لكن ملفات `data/processed/phase10_3` و`data/metadata/*.sqlite3` غائبة عن Git مما يكسر اختبارات المرحلة 10.
- `checkpoints/` (`16` ملف `.pt` بإجمالي `~128 MB`): أوزان نماذج ثنائية مخزنة مباشرة في Git؛ نقطة الحفظ النشطة `checkpoints/v1_2/nourai_v1_2_model.pt` (`19.5 MB`) تحتوي على `4,871,168` معاملاً وتعاني من فرط التخصيص (`Overfitting`) على 6 جمل محفوظة.
- `releases/` (`v1.0.0`, `v1.1.0`, `v1.2.0` + `active_release.json`): حزم إصدارات؛ حزمة `v1.2.0` تعاني من **فشل تطابق `SHA-256` في 3 ملفات** وتضارب في `model_config.json`.
- `deployment/production.py` (`24,312` بايت) و`deployment/release_and_lifecycle.py` (`28,798` بايت): خادم `ThreadingHTTPServer` مع دعم TLS 1.3 اختياري ونسخ احتياطي لـ `SQLite` وأدوات دورة حياة الإصدارات.
- `security/audit.py` (`11,110` بايت): فحوص المرحلة `H` و`I`؛ دالة `redact_sensitive_text` غير مستخدمة في الخادم الفعلي، وفحص `run_stage_i_security_verification` يفشل لو شُغّل على الوضع الافتراضي الحالي.
- `docs/` (`4` ملفات Markdown صغيرة جداً من `10` إلى `13` سطراً فقط): توثيق مختصر لـ `NourAI`، بدون أي مواصفات لـ `JEBREX AI`.
- `tests/` (`51` ملف اختبار تضم `262` دالة اختبار): `250` تنجح، `11` تفشل، `1` متجاوزة.
