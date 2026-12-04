# تدقيق البنية التحتية والأداء وقابلية التوسع (`INFRASTRUCTURE_AUDIT.md`)

يغطي هذا التقرير تدقيق البنية التحتية و`DevOps` (`القسم 5.K`) وتدقيق الأداء وقابلية التوسع وسيناريوهات الحمل العالي (`القسم 5.M`).

---

## 1. تدقيق البنية التحتية و`DevOps` (`Infrastructure & DevOps`)

| المكوّن | الموجود فعلياً | الفجوات والمشاكل المكتشفة | الحالة |
|---|---|---|---|
| **`Dockerfile`** | ملف من 9 أسطر (`python:3.11-slim`, المنفذ `7860`) | **يعمل بصلاحية `root`** (لا يوجد `USER`)؛ لا يوجد `.dockerignore` فينسخ `COPY . .` أكثر من `140 MB` من ملفات `.pt` والتقارير؛ لا يوجد `HEALTHCHECK` (`FND-024`) | `PARTIALLY_IMPLEMENTED` |
| **`Docker Compose`** | غير موجود في الفرع الحالي | لا يوجد ملف `docker-compose.yml` لتشغيل التطبيق مع `PostgreSQL` و`Redis` و`Prometheus` محلياً | `NOT_IMPLEMENTED` |
| **إعدادات الإنتاج والتطوير** | `configs/phase21_production.json`, `render.yaml`, `firebase.json` | تضارب منافذ (`8080` في `phase21_production.json` مقابل `7860` في `Dockerfile` و`0` في `run_nourai.py`)؛ خطة `plan: free` في `render.yaml` تمحو البيانات المحلية | `PARTIALLY_IMPLEMENTED` |
| **`CI/CD`** | `.github/workflows/firebase-hosting-merge.yml` | **ينشر مباشرة إلى `live` دون تشغيل أي اختبار `pytest` أو فحص أمني أو تدقيق أنواع (`FND-023`)** | `PARTIALLY_IMPLEMENTED` |
| **`HTTPS` / Reverse Proxy / Cloudflare** | دعم `TLS 1.3` محلي بشهادة ذاتية التوقيع في `production.py`؛ استضافة Firebase/Render | لا يوجد إعداد وكيل عكسي (`Nginx`/`Caddy`) ولا قواعد `Cloudflare WAF`؛ كما يُرسل `Strict-Transport-Security` حتى عبر `HTTP` العادي (`production.py:262`) | `PARTIALLY_IMPLEMENTED` |
| **`PostgreSQL HA` / `Redis` / `BullMQ` / `Transactional Outbox`** | غير موجودة | غياب كامل للبنية الموزعة وطوابير المهام الموثوقة (`FND-021`, `FND-022`) | `NOT_IMPLEMENTED` |
| **المراقبة (`Prometheus`, `Grafana`, `AlertManager`, `Sentry`)** | فئة `SystemMonitor` بدائية تحفظ `request_latency_ms` داخل جدول `SQLite` | لا يوجد مسار `/metrics` بصيغة Prometheus، ولا لوحات Grafana، ولا قواعد تنبيه، ولا ربط Sentry، وتم تعطيل سجل الطلبات في `production.py:246` (`FND-030`) | `PARTIALLY_IMPLEMENTED` |
| **`Rollback` & Disaster Recovery** | `scripts/rollback_release.py` للتبديل بين إصدارات النموذج + نسخ `SQLite` محلي | فشل تحقق `SHA-256` في 3 ملفات داخل `releases/v1.2.0/SHA256SUMS.txt` (`FND-012`)؛ وغياب النسخ الاحتياطي السحابي المشفر | `BROKEN` / `PARTIALLY_IMPLEMENTED` |

---

## 2. تدقيق الأداء وقابلية التوسع (`Performance & Scalability — القسم 5.M`)

### 2.1 المقاييس الفعلية المقيسة أثناء التدقيق
أثناء الفحص المعزول على وحدة المعالجة المركزية (`CPU`، بايثون `3.15.2`، `PyTorch 2.15.0+cpu`):
- **نقطة الحفظ المحمّلة (`v1_2_model.pt` — `4,871,168` معاملاً):**
  - زمن أول توكن (`TTFT`): **`11.19 ms` – `17.89 ms`**.
  - سرعة التوليد على خيط واحد (`Single Thread CPU`): **`46.68` – `60.76` بايت-توكن/ثانية** (أي نحو `1` ثانية لكل `50` توكن).
- **اختبار الضغط المصغر الموجود في الكود (`api/security_performance.py:110`):** يختبر `16` طلباً فقط عبر `4` خيوط بتوليد `6` توكنات فقط.

### 2.2 نقاط الاختناق القاتلة تحت الحمل (`Architectural Bottlenecks`)
1. **التنفيذ المتزامن الحاجز (`Blocking CPU & Network I/O`):**
   - `ThreadingHTTPServer` ينشئ خيط نظام تشغيل جديداً لكل طلب دون سقف أقصى لعدد الخيوط (`Unbounded Thread Spawning`)!
   - كل طلب محادثة يشغّل إما استدلال `PyTorch` كثيف الحساب على `CPU` (يتنازع على `GIL` وخيوط `OpenMP/MKL`) أو ينتظر استدعاءات `urlopen` خارجية متسلسلة تصل مهلتها المجمعة إلى **`>20` ثانية** (`Wikipedia 4.5s + Summary 3.5s + DuckDuckGo 4.0s + Google News 4.5s + Gemini/Pollinations 8.5s` في `nourai/web_search.py` لأنها تُستدعى بالتتابع لا بالتوازي!).
2. **قفل الكتابة المتزامن في `SQLite` عند كل طلب HTTP:**
   - في `production.py:221`، يستدعي الخادم `self.db.record_metric("request_latency_ms", latency_ms)` بعد **كل طلب HTTP** (بما في ذلك `GET /` و`GET /health`!) فاتحاً اتصال `SQLite` جديداً ومنفذاً عملية `INSERT + COMMIT` متزامنة على القرص!
3. **استنزاف الذاكرة (`Memory Leaks & Preloading`):**
   - `SessionManager._load_from_db()` يحمّل سجل رسائل جميع المستخدمين في الذاكرة العشوائية.
   - `RateLimiter._events` (`api/backend.py:196`) لا يحذف مفاتيح المستخدمين/العناوين الخاملة أبداً، ما يسبب نمواً مستمراً للذاكرة.

---

## 3. التقييم الهندسي لسيناريوهات الحمل المطلوبة (بدون ادعاءات غير مختبرة)

التزاماً بالقاعدة الصارمة: *"لا تدّعِ أن المشروع يتحمل هذه الأرقام دون اختبارات فعلية"*، لم تتوفر أداة اختبار حمل خارجية (`k6` / `Locust`) ولا بيئة خادم إنتاجي مهيأة، ويُثبت التحليل الهندسي للكود الحالي ما يلي:

| السيناريو المطلوب | القدرة الفعلية للنظام الحالي | السبب الفني المؤكد من الكود |
|---|---|---|
| **10,000 زائر يومياً** (`~0.12` طلب/ثانية في المتوسط، و`1–3` طلبات/ثانية في الذروة) | **غير متحقق منه عملياً — سيفشل وظيفياً تحت الاستخدام الحقيقي** | بسبب مشاركة عنوان `127.0.0.1` في محدد المعدل (`30` ضيفاً/دقيقة عالمياً لكل الزوار! `production.py:255`)، وفتح اتصال `SQLite` لكل طلب، ونمو قاموس الجلسات في الذاكرة بلا حد |
| **5,000 مستخدم متزامن** (`5,000 Concurrent Connections / Active Streams`) | **يفشل قطعاً (`GUARANTEED FAILURE`)** | `ThreadingHTTPServer` سيحاول إنشاء `5,000` خيط بايثون متزامن مع استدلال `PyTorch CPU` متزاحم وقفل كتابة `SQLite` متسلسل (`sqlite3.OperationalError: database is locked` بعد مهلة `10s`) واستنزاف فوري للذاكرة والمعالج |
| **اختبار الذروة المفاجئة (`Spike Testing`)** | **يفشل قطعاً (`GUARANTEED FAILURE`)** | لا يوجد طابور تنظيم حمل (`BullMQ`/`Semaphore`)، ولا حد أقصى لحجم الطلبات أو عدد الخيوط، وأول `31` زائراً خلال دقيقة واحدة سيغلقون التسجيل كضيف بـ `429` لبقية الزوار |
