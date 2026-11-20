# PHASE 20 — تقرير تأمين الوسيط الخلفي للإنتاج (Production Security & Gateway Hardening)

> **تاريخ التنفيذ:** `2026-11-20` | **الفرع:** `dev/v3.7` (نقطة الحفظ: `phase18-19-checkpoint` عند `c310e1b`)

---

## 1. الملخص التنفيذي

1. تم تنفيذ تأمين شامل للوسيط الخلفي `SecureAIGateway` والخادم `NourAIBackend` عبر واجهة تحقق Firebase ID Token (`FirebaseIDTokenVerifier` + `MockFirebaseTokenVerifier` للاختبارات) تتحقق من `Signature`, `aud`, `iss`, `exp`, `iat` وتستخرج الهوية حصراً من `sub/uid` الموثق مع منع انتحال الهوية (`403`) وإزالة التوكن المشترك `"local-browser-session"`.
2. تم استبدال عدادات الذاكرة المؤقتة بمحرك حصص دائم بقاعدة SQLite (`PersistentQuotaManager` بجدولي `quota_usage` و`quota_events`) بمعاملات ذرّية `BEGIN IMMEDIATE` وقفل خيوط يمنع حالات التسابق (`20` طلباً متزامناً)، مع حدود منفصلة للدقيقة والساعة واليوم، وسقف عام `GLOBAL_DAILY_CAP`، وتنظيف تلقائي لبيانات 30 يوماً، وإغلاق آمن (`Fail-Closed 503`) عند تعطل التخزين.
3. تم ضبط حوكمة التكلفة افتراضياً على `ALLOW_PAID_PROVIDERS=false` لتعطيل `OpenAI` المدفوع افتراضياً ومنع التحويل التلقائي إليه، مع إضافة `Kill Switch`، وسقف `PAID_DAILY_REQUEST_CAP`، وسقف `PAID_DAILY_COST_USD_CAP`، وتسجيل الـ `Tokens` والتكلفة التقديرية في `stages_log`.
4. تم تشديد `Content-Security-Policy` بحصر `connect-src` في `'self'` ونطاقي مصادقة Firebase ونطاق الخادم الخلفي فقط، وتوحيد `redact_secrets` و`contains_sensitive_secret` لتغطية 11 نمط أسرار (بما فيها `PEM Private Keys` و`JWT` و`Authorization`) قبل الحفظ في SQLite أو التسجيل.
5. اجتازت مجموعة اختبارات المستودع الكاملة (`511` عنصر اختبار في `68` ملفاً) بنجاح **`510` اختبار ناجح، `0` فاشل، و`1` متخطى (`SKIPPED_NO_KEY`)** مع تغطية كود إجمالية **`81%`** للملفات الثلاثة المحورية.

---

## 2. جدول التنفيذ

| البند | الحالة | الملفات | الاختبارات |
| :--- | :---: | :--- | :--- |
| **C1 Authentication** | **منفذ ومختبر** (محلياً عبر `FirebaseIDTokenVerifier` + `MockFirebaseTokenVerifier`؛ الربط الحي بـ Firebase يتطلب تهيئة مفاتيح الإنتاج) | `api/gateway.py`, `api/backend.py`, `ui/index.html` | `test_c1_firebase_auth_valid_empty_expired_forged_tampered_aud_iss_and_impersonation` |
| **C2 Persistent Quotas** | **منفذ ومختبر** (تخزين SQLite ذرّي دائم محلياً؛ يتطلب Persistent Disk أو PostgreSQL/Redis على Render) | `api/gateway.py`, `api/backend.py`, `render.yaml` | `test_c2_persistent_quotas_restart_survival_retention_and_global_cap`, `test_c2_concurrent_20_requests_atomic_race_condition_and_storage_failure` |
| **C3 Cost Governance** | **منفذ ومختبر** | `api/gateway.py`, `api/backend.py`, `render.yaml` | `test_c3_cost_governance_paid_disabled_by_default_caps_and_kill_switch` |
| **C4 CSP & Headers** | **منفذ ومختبر** | `api/backend.py`, `firebase.json`, `ui/index.html` | `test_c4_csp_headers_and_user_isolation`, `test_stage_d_e2e_live_http_and_ui_js_xss_defense` |
| **C5 Secret Redaction** | **منفذ ومختبر** | `nourai/orchestrator.py`, `api/gateway.py`, `api/backend.py`, `nourai/memory_and_rag.py`, `ui/index.html` | `test_c5_all_secret_patterns_detected_and_redacted` (11 نمطاً), `test_c5_multiple_secrets_in_arabic_text_and_exception_leakage` |

---

## 3. نتائج الاختبارات الفعلية

### الأوامر المنفذة
1. فحص عدد الاختبارات:
   `D:\NourAI\.venv\Scripts\python.exe -m pytest --collect-only -q -p no:cov -p no:cacheprovider --basetemp="..."`
2. تشغيل اختبارات المرحلة 20:
   `D:\NourAI\.venv\Scripts\python.exe -m pytest tests\test_phase20_production_gateway.py -p no:cov -p no:cacheprovider -rs -q`
3. تشغيل اختبارات المستودع بالكامل (D4):
   `D:\NourAI\.venv\Scripts\python.exe -m pytest -q --tb=short -p no:cov -p no:cacheprovider --basetemp="..." -rs`

### ملخص نتائج الاختبارات الكاملة (D4)

| المؤشر | القيمة الفعلية | التفاصيل |
| :--- | :---: | :--- |
| **إجمالي ملفات الاختبار** | `68` ملفاً | شاملة `tests/test_phase20_production_gateway.py` (`18` عنصراً) |
| **عدد الاختبارات المكتشفة** | **`511`** | `493` قبل المرحلة 20 + `18` في المرحلة 20 |
| **عدد الاختبارات الناجحة (Passed)** | **`510`** | بنسبة نجاح `100%` من الاختبارات المنفذة |
| **عدد الاختبارات الفاشلة (Failed)** | **`0`** | تم إصلاح الاختبارين القديمين في `test_v31_upgrade.py` و`test_v32_upgrade.py` |
| **عدد الاختبارات المتخطاة (Skipped)** | **`1`** | `test_d3_live_gemini_gateway_request_if_key_present` (`SKIPPED_NO_KEY: GEMINI_API_KEY is not present in environment`) |
| **الاختبارات التي فشلت قبل PHASE 20** | `2` | `test_v31_upgrade.py::test_control_center_dashboard_and_api_integration` و`test_v32_upgrade.py::test_control_center_2_api_research_projects_and_monitoring` (بسبب تعريب عنوان `control_center.html` وترقية الإصدار إلى `3.7.0`) |
| **الاختبارات التي فشلت بسبب PHASE 20** | **`0`** | صفر انحدار بعد تحديث تهيئة المزود المدفوع في اختبارات المحاكاة للمرحلة 19 |

---

## 4. تغطية الكود (D5 — Code Coverage)

الأمر المنفذ:
`D:\NourAI\.venv\Scripts\python.exe -c "import torch, coverage, pytest; cov = coverage.Coverage(source=['api.gateway', 'api.backend', 'nourai.orchestrator']); cov.start(); pytest.main([...]); cov.stop(); cov.report()"`

| الملف | إجمالي العبارات (`Stmts`) | غير المغطاة (`Miss`) | نسبة التغطية الفعلية (`Cover`) |
| :--- | :---: | :---: | :---: |
| `nourai/orchestrator.py` | `337` | `14` | **`96%`** |
| `api/gateway.py` | `476` | `76` | **`84%`** |
| `api/backend.py` | `779` | `219` | **`72%`** |
| **الإجمالي (`TOTAL`)** | **`1,592`** | **`309`** | **`81%`** |

---

## 5. إعدادات الخادم المطلوبة (أسماء متغيرات البيئة فقط — بدون قيم)

- **المصادقة والأمان:**
  - `NOURAI_SECRET_KEY`
  - `FIREBASE_PROJECT_ID`
  - `NOURAI_TRUSTED_PROXIES`
  - `NOURAI_MAX_BODY_BYTES`
- **حوكمة التكلفة والحصص:**
  - `ALLOW_PAID_PROVIDERS` (الافتراضي الإلزامي: `"false"`)
  - `PAID_KILL_SWITCH` (الافتراضي: `"false"`)
  - `GLOBAL_DAILY_CAP`
  - `PAID_DAILY_REQUEST_CAP`
  - `PAID_DAILY_COST_USD_CAP`
- **مفاتيح مزودي الذكاء الاصطناعي (على الخادم فقط):**
  - `GEMINI_API_KEY`
  - `GROQ_API_KEY`
  - `OPENROUTER_API_KEY`
  - `OPENAI_API_KEY` (معطّل افتراضياً ما لم يُفعّل `ALLOW_PAID_PROVIDERS=true`)

---

## 6. المخاطر المتبقية (مرتبة حسب الأولوية)

1. **[حرجة — بيئة استضافة Render Free Plan]:** ملف `render.yaml` يستخدم `plan: free` بدون قرص دائم (`Persistent Disk`)؛ ورغم أن `PersistentQuotaManager` يحفظ الحصص بشكل دائم في SQLite عبر إعادة تشغيل العملية محلياً، فإن إعادة بناء الحاوية على Render Free Plan تمسح نظام الملفات المحلي. **الحل للإنتاج العام:** إما ربط `Render Persistent Disk`، أو ربط قاعدة `PostgreSQL / Redis` خارجية.
2. **[عالية — التحقق الحي من تواقيع RS256 لـ Firebase في الإنتاج]:** للتحقق من تواقيع `RS256` الحية الصادرة من Google SecureToken في بيئة الإنتاج، يجب تثبيت حزمة `google-auth` (أو `firebase-admin`) في بيئة خادم الإنتاج وتفعيل Firebase Anonymous Auth في كود الواجهة الأمامية المتصل بمشروع Firebase `ypyai-95ca7`.
3. **[متوسطة — بقاء `'unsafe-inline'` في `firebase.json`]:** ما يزال ملف `ui/index.html` (`3,907` أسطر) يضم كود JS وCSS داخلياً، مما يضطر `firebase.json` للإبقاء على `'unsafe-inline'` (بينما يستخدم `api/backend.py` بصمات `'sha256-...'` بدون `'unsafe-inline'`). **دين تقني:** تفكيك `ui/index.html` إلى ملفات `.js` و`.css` منفصلة.
4. **[منخفضة — تحذير إهمال `torch.ao.quantization`]:** يظهر تحذير `DeprecationWarning` في `nourai/neural/audit_and_optimize.py:77` على PyTorch 2.15.

---

## 7. خطوات التشغيل والنشر المستقبلية (موثقة فقط — لم يتم تنفيذها)

```powershell
# 1. التشغيل المحلي للخادم المؤمّن:
D:\NourAI\.venv\Scripts\python.exe D:\NourAI\run_nourai.py --no-browser --host 127.0.0.1 --port 8080

# 2. أمر إنشاء Commit المحلي المقترح للمرحلة 20 (بعد موافقة المستخدم):
git add api/gateway.py api/backend.py nourai/orchestrator.py nourai/memory_and_rag.py ui/index.html firebase.json render.yaml tests/test_v31_upgrade.py tests/test_v32_upgrade.py tests/test_phase19_secure_ai_gateway.py tests/test_phase20_production_gateway.py reports/PHASE_20_READ_ONLY_AUDIT.md reports/PHASE_20_REPORT.md
git commit -m "Phase 20: Production security & gateway hardening (Firebase auth verifier, persistent SQLite quotas, cost governance, CSP & secret redaction)"

# 3. أوامر الرفع والنشر المستقبلية (بعد موافقة المستخدم واستكمال قرص التخزين الدائم):
git push origin dev/v3.7
firebase.cmd deploy --only hosting --project ypyai-95ca7
```

---

## 8. النسخة الاحتياطية وبصمات SHA256 (Stage B)

- **مسار النسخة الاحتياطية:** `D:\NourAI\.backup\pre-phase20\`
- **ملف البيان:** `D:\NourAI\.backup\pre-phase20\sha256_manifest.json` (`"all_matched": true`)

| الملف | الحجم (بايت) | SHA256 الأصلي والمطابق في النسخة الاحتياطية | المطابقة |
| :--- | :---: | :--- | :---: |
| `api/gateway.py` | `18,521` | `62B14B1392A95551B4272B1F5ABA3AD60887E09DD94FBFB027BAA0678F6B8662` | `True` |
| `api/backend.py` | `69,016` | `54712CA2AD53E7D4C6F067F495AAD9A23086BC0A9498661D2812C828D0D5C3EF` | `True` |
| `nourai/orchestrator.py` | `23,502` | `0FF926E07AE286A14ED7A1EB9F32443AFDBCAD549E7B000E28E0267C79529337` | `True` |
| `nourai/memory_and_rag.py` | `16,972` | `CDC2D267617CA4C11F296CCF1428717AB79F8E18C09ECC142A9511294F94FA92` | `True` |
| `ui/index.html` | `203,259` | `56EB0680DC1E93B39600FB02D2C0A0234A99FEFE60A2CDAFDE272709FED77717` | `True` |
| `firebase.json` | `1,844` | `F06830D5F165CAFCB679DAC4800169637A68C6E24FAB21E73E34D5727667DD6B` | `True` |
| `render.yaml` | `741` | `C7000413C750A3CD706D50551FBF84350E575EC677E72AAF879CDE98E0A56983` | `True` |
| `tests/test_v31_upgrade.py` | `8,086` | `693AC4FB3BED4EACE4502368D0E0546F7E6EB96AF52C30DB3DE6D9D994C82CA4` | `True` |
| `tests/test_v32_upgrade.py` | `4,900` | `AC1AD2E6B17CD233BDAFAD3B3B702D232A562980235653A991F5E7057084C2F8` | `True` |

---

## 9. الملفات المتغيرة وبوابة القبول النهائية (Stage F)

### الملفات الجديدة والمعدلة في PHASE 20
- **ملفات جديدة:**
  - `reports/PHASE_20_READ_ONLY_AUDIT.md`
  - `reports/PHASE_20_REPORT.md`
  - `tests/test_phase20_production_gateway.py`
- **ملفات معدلة:**
  - `api/gateway.py`
  - `api/backend.py`
  - `nourai/orchestrator.py`
  - `nourai/memory_and_rag.py`
  - `ui/index.html`
  - `firebase.json`
  - `render.yaml`
  - `tests/test_phase19_secure_ai_gateway.py`
  - `tests/test_v31_upgrade.py`
  - `tests/test_v32_upgrade.py`

### بوابة القبول النهائية (Stage F Verdict)
- جميع الشروط البرمجية الـ 10 محققة ومثبتة بالاختبارات المحلية (`510/510` ناجحة، `0` فاشلة).
- **تصنيف الجاهزية للنشر العام:** **جاهز برمجياً على المستوى المحلي، ومشروط قبل النشر السحابي العام** بربط قرص تخزين دائم (`Persistent Disk` أو `PostgreSQL/Redis`) على Render وتثبيت `google-auth` للتحقق الحي من مفاتيح `RS256` العامة لـ Firebase.
