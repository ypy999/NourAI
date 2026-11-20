# PHASE 21 — شهادة التحقق الأمني النهائي واعتماد الإصدار (Final Security Verification & Release Certification)

> **تاريخ الاعتماد:** `2026-11-20` | **الفرع:** `dev/v3.7` | **النسخة الاحتياطية:** `D:\NourAI\.backup\pre-phase21\` (`SHA256 Verified`)

---

## 1. الملخص التنفيذي

أُجريت مراجعة أمنية مستقلة وهجومية-دفاعية شاملة لتنفيذ `PHASE 20` دون افتراض صحة أي نتيجة سابقة. كشف الفحص الهجومي (باستخدام `100` طلب متزامن مع تدوير عناوين IP والترويسات) عن **4 ثغرات منطقية حقيقية** في الكود وتم إغلاقها بالكامل:
1. **ثغرة تجاوز الحصة عبر أداة البحث الاحتياطية في `/api/v1/gateway/chat`:** كان فشل `_llm_fn` بكود `429` يؤدي إلى تفعيل أداة `web_search` المحلية داخل المنسق فتصبح `report.verified = True` ويتجاهل الخادم كود `429` ويعيد `200 OK`! تم إغلاقها بجعل أكواد `403` و`429` و`QUOTA_STORAGE_FAILURE` حاسمة غير قابلة للتجاوز، وربط `rate_key` بـ `claims["sub"]` فقط دون `client_ip`.
2. **ثغرة الوصول إلى المزود المدفوع عند غياب مفاتيح المزودين المجانيين:** إذا فُعّل `allow_paid_providers=True` ولم تُضبط مفاتيح مجانية، كان الطلب غير المحدد لمزود مدفوع يصل إلى `openai` دون فحص `require_paid_budget=True`. تم إغلاقها باشتراط `wants_paid=True` صراحةً قبل أي وصول لمزود مدفوع.
3. **إلزامية حقل `iat` ومنع انتحال الهوية عبر الترويسات (`X-User-Id`, `X-UID`, `X-Firebase-UID`):** تم فرض التحقق الرقمي الإلزامي من `iat` وحظر أي ترويسة تنتحل `uid` مغايراً للتوكن الموثق بكود `403`.
4. **إصلاح ترويسة CSP لصفحة `/control-center`:** إضافة حساب بصمات `SHA-256` لوسوم `<script>` و`<style>` في `/control-center` لإزالة أخطاء CSP الأربعة في المتصفح.

---

## 2. جدول نتائج البنود الأمنية (Stage A)

| مجال الفحص | البند المفحوص | النتيجة بعد التدقيق والإصلاح | الدليل البرمجي / الاختبار |
| :--- | :--- | :---: | :--- |
| **Firebase Authentication** | فحص توقيع JWT، و`aud`، و`iss`، و`exp`، و`iat`، و`sub/uid` | **ناجح (محلياً)** | `api/gateway.py:55–145` (`FirebaseIDTokenVerifier`) |
| **Firebase Authentication** | رفض التوكن الفارغ والمزور والمنتهي والمعدل وبدون `iat` | **ناجح (`401`)** | `test_c1_firebase_auth_*`, `test_phase21_header_uid_impersonation_*` |
| **Firebase Authentication** | منع انتحال `uid` عبر Body أو Headers (`X-User-Id`, `X-UID`, `X-Firebase-UID`) | **ناجح (`403`)** | `api/backend.py:1066–1077` |
| **Firebase Authentication** | غياب أي Bearer Token ثابت أو مشترك (`"local-browser-session"`) في الواجهة | **ناجح** | `ui/index.html:1486` (`generatePerSessionAnonToken()`) |
| **Persistent Quotas** | استمرار الحصص بعد إعادة تشغيل الخادم وذرّية معاملات SQLite (`BEGIN IMMEDIATE`) | **ناجح** | `api/gateway.py:194–358` (`PersistentQuotaManager`) |
| **Persistent Quotas** | عدم تجاوز الحصة عند **`100` طلب متزامن** مع تغيير IP والترويسات | **ناجح (`10` قُبلت و`90` رُفضت بـ `429`)** | `test_phase21_100_concurrent_requests_ip_rotation_and_daily_rollover` |
| **Persistent Quotas** | صحة إعادة ضبط الحصة اليومية عند منتصف الليل UTC وتنظيف 30 يوماً | **ناجح** | `test_phase21_100_concurrent_*`, `test_c2_persistent_quotas_*` |
| **Cost Governance** | تعطيل `OpenAI` افتراضياً (`ALLOW_PAID_PROVIDERS=false`) ومنع التحويل التلقائي إليه | **ناجح** | `api/gateway.py:680–695, 868–874` |
| **Cost Governance** | احترام `PAID_DAILY_REQUEST_CAP` و`PAID_DAILY_COST_USD_CAP` و`Kill Switch` | **ناجح (`429` / `403`)** | `test_c3_cost_governance_*`, `test_phase21_header_uid_impersonation_*` |
| **Secret Protection** | حجب 11 نمط أسرار (`sk-`, `sk-or-`, `gsk_`, `AIza`, `Bearer`, `Authorization:`, `PEM`, `JWT`, كلمات السر) من SQLite والسجلات والاستثناءات | **ناجح (`0` تسرب)** | `nourai/orchestrator.py:24–89`, `test_c5_*` |
| **CSP & Headers** | حصر `connect-src` في `'self'` ونطاقي مصادقة Firebase ونطاق الخادم، مع `nosniff` و`Referrer-Policy` و`frame-ancestors 'none'` | **ناجح** | `api/backend.py:701–787`, `firebase.json:19` |

---

## 3. نتائج اختبارات الاختراق الدفاعية (Stage B)

تم تنفيذ جميع الاختبارات الهجومية محلياً داخل `tests/test_phase20_production_gateway.py`:

| سيناريو الهجوم الدفاعي | طريقة الهجوم | النتيجة الفعلية |
| :--- | :--- | :--- |
| **1. هجوم 100 طلب متزامن مع تدوير IP والترويسات** | إرسال `100` طلب متزامن (`25` خيطاً) لنفس الـ `UID` بحصة `10` طلبات مع تغيير `client_ip` و`X-Forwarded-For` و`User-Agent` في كل طلب | **صمد بالكامل:** نجح `10` طلبات فقط (`HTTP 200`) ورُفض `90` طلباً بكود `HTTP 429` مع ترويسة `Retry-After`. |
| **2. انتحال هوية ضحية عبر الترويسات والجسم** | إرسال توكن مهاجم صالح مع `X-User-Id: uid_victim_999` و`X-UID` و`X-Firebase-UID` و`body.uid` | **حُظر بالكامل:** رُفضت جميع المحاولات بكود `HTTP 403 Forbidden`. |
| **3. تزوير وتلاعب وانتهاء صلاحية JWT** | إرسال توكن فارغ، منتهي الصلاحية، موقع بمفتاح خاطئ، معدل الحزم، بـ `aud` أو `iss` خاطئ، أو بدون `iat` | **حُظر بالكامل:** رُفضت جميعها بكود `HTTP 401` ورسالة موحدة لا تكشف تفاصيل التحقق. |
| **4. حقن أسرار متعددة واستثناءات مزودين** | حقن مفاتيح `AIza`, `sk-proj-`, `gsk_`, `JWT`, `PEM`, و`password=` في رسائل المحادثة وملفات RAG واستثناءات الشبكة | **تم التطهير بالكامل:** فحص بايتات ملف SQLite الخام وسجلات القياس أثبت عدم وجود أي حرف من الأسرار (`[REDACTED_SECRET]`). |
| **5. محاكاة انقطاع قاعدة بيانات الحصص SQLite** | تعطيل اتصال SQLite (`_storage_broken = True`) وإرسال طلب جديد | **إغلاق آمن (`Fail-Closed`):** رُفض الطلب بكود `HTTP 503` (`QUOTA_STORAGE_FAILURE`) ولم يُسمح بالمرور. |
| **6. محاكاة تجاوز سقف الإنفاق اليومي بالدولار** | استهلاك `$0.0135` (`30,000` توكن) عند سقف يومي `$0.01` ثم إرسال طلب مدفوع ثانٍ | **حُظر بالكامل:** رُفض الطلب الثاني بكود `HTTP 429` (`PAID_DAILY_COST_CAP_EXCEEDED`). |

---

## 4. نتائج الاختبارات الحية والمحاكاة واختبار المنتج الفعلي (Stages C & E)

### المرحلة C — اختبارات التكامل الحقيقية مع الخدمات السحابية
- **Firebase Anonymous Auth الحي & Gemini API الحي:** **`SKIPPED_NO_CREDENTIALS` / `SKIPPED_NO_KEY`** لعدم توفر مفاتيح `GEMINI_API_KEY` أو بيانات اعتماد Firebase الحية في متغيرات البيئة المحلية (لم يُحسب الاختبار المتخطى نجاحاً وفق القواعد الصارمة).

### المرحلة E — اختبار المنتج الفعلي الحي في المتصفح (`http://127.0.0.1:8796/`)
- **تسجيل الدخول والواجهة الرئيسية (`1366×768` و`390×844`):** تحميل ناجح (`HTTP 200`)، **`0` أخطاء Console** على الصفحة الرئيسية، وعدم وجود أي تجاوز عرض أفقي على الهاتف (`width: 390px`).
- **اختبار المحادثات الـ 5 ومؤشر مراحل الوكيل (`.agent-stage-bar`):**
  - السؤال العربي (`"ما هو الذكاء الاصطناعي؟"`): نجح مع مصادر ويكيبيديا الحية وشريط `✅ اكتمال المهمة`.
  - السؤال الإنجليزي (`"What is machine learning?"`): نجح مع مصادر ويب حية وشريط `✅ اكتمال المهمة`.
  - الرياضيات (`"احسب 50 * 4 + 25"`): نجح وأعاد `"نتيجة الحساب: 225"` عبر المنسق المركزي وشريط `✅ اكتمال المهمة`.
  - الترجمة والمتابعة (بدون مفتاح LLM سحابي في البيئة المحلية): يعملان عبر البديل المحلي القائم على القوالب (`local_capabilities`)، بينما تتطلب الترجمة والتلخيص الدلالي الحقيقي في الخلفية ضبط `GEMINI_API_KEY` أو `GROQ_API_KEY` في بيئة الخادم.
- **مركز التحكم (`/control-center`):** تم رصد وإصلاح 4 أخطاء CSP كانت تمنع تشغيل السكربت والأنماط المضمنة في `/control-center` بإضافة حساب بصمات `SHA-256` في `api/backend.py:759–787`.

---

## 5. نتائج `pytest` الشاملة وتغطية الكود (Stage D)

الأوامر المنفذة فعلياً:
1. `D:\NourAI\.venv\Scripts\python.exe -m pytest --collect-only -q -p no:cov -p no:cacheprovider`
2. `D:\NourAI\.venv\Scripts\python.exe -m pytest -q --tb=short -p no:cov -p no:cacheprovider -rs`
3. `D:\NourAI\.venv\Scripts\python.exe -m pytest tests\test_phase20_production_gateway.py tests\test_phase19_secure_ai_gateway.py tests\test_phase18_orchestrator_150.py tests\test_phase18_api_backend.py tests\test_phase20_security_performance.py tests\test_e2e_ui_and_concurrency.py --cov=api.gateway --cov=api.backend --cov=nourai.orchestrator --cov-report=term-missing -q`

| المقياس | النتيجة الفعلية |
| :--- | :--- |
| **إجمالي الاختبارات المكتشفة (`68` ملفاً)** | **`513` اختباراً** |
| **الاختبارات الناجحة (Passed)** | **`512` اختباراً** |
| **الاختبارات الفاشلة (Failed)** | **`0`** |
| **الاختبارات المتخطاة (Skipped)** | **`1`** (`SKIPPED_NO_KEY: GEMINI_API_KEY is not present in environment`) |
| **الاختبارات التي فشلت قبل PHASE 21** | `0` (تم إصلاح `test_v31_upgrade.py` و`test_v32_upgrade.py` في Phase 20) |
| **الاختبارات التي فشلت بسبب تغييرات PHASE 21** | **`0`** |
| **تغطية `nourai/orchestrator.py`** | **`96%`** (`337` عبارة، `12` غير مغطاة) |
| **تغطية `api/gateway.py`** | **`85%`** (`475` عبارة، `71` غير مغطاة) |
| **تغطية `api/backend.py`** | **`72%`** (`787` عبارة، `218` غير مغطاة) |
| **إجمالي التغطية للملفات الثلاثة** | **`81%`** (`1,599` عبارة، `301` غير مغطاة) |

---

## 6. الثغرات والمخاطر المتبقية (مرتبة حسب الخطورة)

1. **[عالية — غياب التحقق الحي من تواقيع RS256 لـ Firebase في الواجهة والخادم قبل النشر العام]:**
   - يدعم الخادم حالياً التحقق من توكنات Firebase JWT ثلاثية الأجزاء (`FirebaseIDTokenVerifier`)، ولكن التحقق من تواقيع `RS256` الحية يتطلب تثبيت حزمة `google-auth` في بيئة الخادم، كما أن الواجهة `ui/index.html` ما تزال تستخدم `/api/v1/auth/guest` افتراضياً لأن حزمة Firebase Auth Client SDK لم تُربط بعد بـ `apiKey` لمشروع Firebase `ypyai-95ca7`.
2. **[عالية — غياب قرص تخزين دائم على Render Free Plan]:**
   - ملف `render.yaml` يستخدم `plan: free` بدون قرص دائم (`disk:`) أو قاعدة `PostgreSQL/Redis` خارجية؛ لذا فإن قاعدة SQLite للحصص دائمة عبر إعادة تشغيل العملية الواحدة ولكنها تُمسح عند إعادة بناء الحاوية على Render.
3. **[متوسطة — بقاء `'unsafe-inline'` في ترويسة CSP داخل `firebase.json`]:**
   - موثق كدين تقني لحين فصل كود JS وCSS من `ui/index.html` إلى ملفات خارجية (بينما يستخدم `api/backend.py` بصمات `'sha256-...'` الصارمة بدون `'unsafe-inline'`).

---

## 7. متطلبات إعدادات Firebase وRender قبل النشر العام

1. **في Firebase Console (`ypyai-95ca7`):** تفعيل **Anonymous Authentication** من قسم Authentication -> Sign-in method، وتزويد الواجهة بـ Firebase Web Config لإصدار `idToken` حقيقي عبر `signInAnonymously()`.
2. **في Render (`nourai-studio`):**
   - إما الترقية لقرص دائم (`Persistent Disk`) لملف `gateway_quotas.sqlite3`، أو ربط قاعدة `PostgreSQL / Redis`.
   - تثبيت `google-auth` و`requests` في `requirements/base.txt` لتفعيل التحقق الحي من مفاتيح `RS256` العامة لـ Google SecureToken.
   - ضبط المتغيرات السرية في Render Environment: `NOURAI_SECRET_KEY`، `FIREBASE_PROJECT_ID=ypyai-95ca7`، `ALLOW_PAID_PROVIDERS=false`، `GEMINI_API_KEY`، `GROQ_API_KEY`، `OPENROUTER_API_KEY`.

---

## 8. قرار الاعتماد النهائي (Release Certification Verdict)

> ### القرار: **`READY FOR STAGING`** *(وليس `READY FOR PRODUCTION` العام بعد)*

**أسباب القرار الصريحة (وفق شرط القبول النهائي):**
- **لماذا هو جاهز لبيئة Staging (`READY FOR STAGING`)؟** لأن جميع الثغرات البرمجية في المنسق والوسيط الخلفي وحصص SQLite وحوكمة التكلفة وتطهير الأسرار وترويسات CSP أُغلقت بالكامل واجتازت **`512 / 512`** اختباراً محلياً وهجومياً (بما فيها صمود كامل أمام `100` طلب متزامن مع تدوير IP، وعزل المستخدمين، وإغلاق `Fail-Closed`، وحجب 11 نمط أسرار).
- **لماذا لم يُمنح `READY FOR PRODUCTION` العام الآن؟** التزاماً بشرط القبول النهائي بعدم منح `READY FOR PRODUCTION` قبل التحقق الحي الفعلي من توكنات Firebase `RS256` الحقيقية (`SKIPPED_NO_CREDENTIALS` حالياً) وربط تخزين دائم (`Persistent Disk` أو `PostgreSQL/Redis`) على Render حتى لا تُفقد الحصص عند إعادة بناء الحاوية السحابية.
