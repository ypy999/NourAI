# JEBREX AI — تقرير إنجاز المرحلة الصفرية (`Phase 0 Completion Report`)

- **التاريخ:** `2026-11-27`
- **النطاق المنفّذ:** `Phase 0 — الاحتواء الأمني الطارئ وإصلاح خط الأساس (TASK-00 + TASK-01)`
- **الفرع البرمجي:** `project_forensic_audit` (انطلاقاً من الالتزام `65fd2cd`)
- **الحالة النهائية للمرحلة:** **`COMPLETED_AND_VERIFIED` (`0 Failed Tests`)**

---

## 1. ملخص تنفيذي

تم تنفيذ جميع متطلبات **المرحلة الصفرية (`Phase 0`)** وفق بروتوكول التنفيذ الصارم في `GEMINI_4_CARBON_EXECUTION_PROMPT.md`، وشمل ذلك:
1. **الاحتواء الأمني الفوري وإصلاح أخطاء التشغيل (`TASK-00`):** إغلاق كافة ثغرات التنفيذ عن بُعد (`RCE`)، وتصعيد الصلاحيات إلى `admin`، وحقن `DOM XSS` عبر `SVG`، وطلبات الخادم المزورة (`SSRF`)، وتوسيع الكيانات/قنابل الضغط (`XXE / Zip Bomb`)، وتزوير الطلبات عبر المواقع (`CSRF`)، وتسريب محادثات وصور المستخدمين إلى `Pollinations.ai`، خطأ `ReferenceError: cleanAnswerFormat` في المتصفح، وتداخل إيقاف البث بين المستخدمين.
2. **إصلاح خط الأساس للاختبارات وبصمات الإصدار (`TASK-01`):** معالجة جميع الاختبارات الـ **`11` الفاشلة** على الاستنساخ النظيف عبر بناء بيئة اختبار حتمية حقيقية (`tests/conftest.py`) وفصل مسارات القراءة والكتابة دون اللجوء إلى تعطيل أو تخطي الاختبارات، مع إصلاح بيانات وبصمات `releases/v1.2.0/` لتطابق نقطة الحفظ الفعلية (`4,871,168` معاملاً) بنسبة `9/9` (`100%`).

---

## 2. مصفوفة المشاكل المغلقة في المرحلة الصفرية (`Closed / Contained Findings`)

| معرّف المشكلة | الخطورة | الوصف المختصر | الإجراء الهندسي المنفّذ | ملفات الدليل والتحقق |
|---|---|---|---|---|
| `FND-002` | `P0` | تصعيد صلاحيات فوري إلى `admin` في `/api/v1/users/register` | فرض `role="user"` دائماً في المسار العام وتجاهل أي قيمة مرسلة في جسم الطلب، وحصر إنشاء حسابات `admin` بالواجهة البرمجية الداخلية الموثوقة `UserManager` | `api/backend.py`, `api/security_performance.py`, `tests/test_phase0_security_regressions.py` |
| `FND-003` | `P0` | تنفيذ أوامر بايثون عن بُعد (`RCE`) عبر `/api/v1/code/run` | إزالة `subprocess` بالكامل من `api/backend.py`، وإرجاع `403 Forbidden` دائماً على `/api/v1/code/run`، وحذف دالة وزر `runPythonCode` من `ui/index.html` | `api/backend.py`, `ui/index.html`, `tests/test_phase0_security_regressions.py` |
| `FND-004` | `P0` | ثغرة `DOM XSS` عند حقن كتل ```` ```svg ```` خام في `innerHTML` | استبدال الحقن المباشر بعرض معزول عبر `<img src="data:image/svg+xml;charset=utf-8,...">` يمنع تشغيل أي سكربتات أو أحداث `onload/onerror`، وتوسيع `escapeHtml` لترميز `"` و`'` | `ui/index.html`, `tests/test_phase0_security_regressions.py` |
| `FND-005` | `P0` | ثغرة `SSRF` في قارئ الروابط `_maybe_read_and_summarize_url` | بناء `validate_safe_external_url()` مع فحص `DNS` وحظر `127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.0.0/16`, `::1`, والعناوين المحجوزة، مع `_SafeRedirectHandler` وسقف قراءة `512 KiB` | `nourai/web_search.py`, `tests/test_phase0_security_regressions.py` |
| `FND-006` | `P0` | انهيار الواجهة بـ `ReferenceError: cleanAnswerFormat is not defined` | تصحيح الاستدعاء في `NourAISelfChecker.verify()` إلى `cleanAnswerText(out)` والتحقق من سلامة كامل حزمة الجافاسكربت عبر `node --check` | `ui/index.html`, `tests/test_phase0_security_regressions.py` |
| `FND-010` | `P0` | تسريب محادثات وصور المستخدمين إلى `text.pollinations.ai` و`image.pollinations.ai` | إزالة جميع استدعاءات وروابط `pollinations.ai` من `ui/index.html` و`nourai/web_search.py` وتضييق `Content-Security-Policy` في `api/backend.py` و`firebase.json` | `ui/index.html`, `nourai/web_search.py`, `api/backend.py`, `firebase.json` |
| `FND-011` | `P0` | إيقاف البث العالمي `_stop_event` يقطع توليد جميع المستخدمين | إضافة سجل أحداث إلغاء معزولة لكل بث (`create_stream_cancel_event` / `cancel_stream`) في `inference/engine.py` وربط `/api/v1/chat/stop` بمعرّفات البث الخاصة بالمستخدم المصادق فقط | `inference/engine.py`, `api/backend.py`, `tests/test_phase0_security_regressions.py` |
| `FND-012` | `P0` | فشل `11` اختباراً على استنساخ نظيف وعدم تطابق `SHA256SUMS.txt` و`model_config.json` | إضافة `tests/conftest.py` وبدائل نظيفة لـ `v1_2_corpus`، وتحديث `releases/v1.2.0/model_config.json` (`4,871,168` معاملاً) و`evaluation_report.json` و`CHANGELOG.md` و`SHA256SUMS.txt` (`9/9` مطابقة) | `tests/conftest.py`, `releases/v1.2.0/*`, `training/initial_training.py`, `corpus/*` |
| `FND-013` | `P1` | كوكيز المصادقة بلا `HttpOnly` وبعمر `7` أيام وتخزين مفتاح Gemini في كوكي | إضافة `HttpOnly; SameSite=Lax` ومطابقة `Max-Age` لعمر التوكن (`3600s`) و`Secure` عبر HTTPS، وفرض فحص `CSRF` على طلبات الكوكيز التعديلية، ونقل مفتاح Gemini الاختياري إلى `sessionStorage`، وإضافة `/api/v1/auth/logout` وإبطال فوري للتوكنات | `api/backend.py`, `ui/index.html`, `tests/test_phase0_security_regressions.py` |
| `FND-014` | `P1` | غياب `Rate Limiting` على `/register` و`/auth/token` وعدم تمرير `client_ip` | تمرير `self.client_address[0]` من `deployment/production.py` إلى `backend.handle_request` وتطبيق `RateLimiter` مستقل لكل عنوان `IP` على التسجيل والمصادقة | `deployment/production.py`, `api/backend.py`, `tests/test_phase0_security_regressions.py` |
| `FND-015` | `P1` | تجاوز `CORS` عبر `origin.startswith("http://localhost")` | استبدال فحص البادئة النصية بتحليل `urlparse(origin).hostname in ("127.0.0.1", "localhost")` لمنع `http://localhost.evil.com` | `api/backend.py`, `tests/test_phase0_security_regressions.py` |
| `FND-016` | `P1` | غياب حارس حقن الأوامر والسياق في الوضع العصبي الافتراضي | توحيد فحص `evaluate_prompt_safety` و`PROMPT_INJECTION_PATTERNS` عبر جميع أوضاع `/chat` و`/chat/stream` وتمرير سياق الرسائل والذاكرة و`RAG` إلى النموذج العصبي؛ اجتياز `run_stage_i_security_verification()` بالكامل | `api/backend.py`, `security/audit.py`, `tests/test_phase0_security_regressions.py` |
| `FND-017` | `P1` | قابلية `XXE` و`Zip/Zlib Bomb` وغياب سقف حجم الطلبات | حظر `<!DOCTYPE` و`<!ENTITY` في `.docx`، وضع سقف `2 MiB` للملف المرفوع و`4 MiB` للنص المفكوك ولباب طلب HTTP (`413 Payload Too Large`) | `nourai/memory_and_rag.py`, `deployment/production.py`, `api/backend.py` |
| `FND-018` | `P1` | عدم حذف مستندات `RAG` عند حذف الحساب وغياب مسار تصدير البيانات | إضافة `clear_user_documents(user_id)` واستدعاؤها مع `revoke_user()` في `DELETE /api/v1/users/me`، وإضافة مسار `GET /api/v1/users/me/export` | `nourai/memory_and_rag.py`, `api/backend.py`, `tests/test_phase0_security_regressions.py` |
| `FND-026` | `P2` | استثناءات `500` غير معالجة عند إرسال JSON تالف أو معاملات غير رقمية | معالجة `JSONDecodeError` و`Content-Length` في `production.py` (`400`/`413`)، ومعالجة `(ValueError, TypeError)` في `GenerationConfig` داخل `backend.py` (`400`) | `deployment/production.py`, `api/backend.py`, `tests/test_phase0_security_regressions.py` |
| `FND-027` | `P2` | نقص توثيق `OpenAPI 3.1` مقابل المسارات الفعلية | تحديث `build_openapi_spec()` و`docs/API_REFERENCE.md` لتغطية جميع المسارات الـ `19` النشطة | `api/backend.py`, `docs/API_REFERENCE.md` |
| `FND-028` | `P2` | نمو غير محدود لقاموس `_events` في `RateLimiter` | إضافة تنظيف تلقائي دوري للمفاتيح المنتهية الصلاحية في `RateLimiter.allow()` | `api/backend.py` |
| `FND-029` | `P2` | إرسال مفتاح Gemini في سلسلة الاستعلام `?key=` | نقل المفتاح إلى الترويسة `"x-goog-api-key"` في `nourai/web_search.py` | `nourai/web_search.py` |
| `FND-031` | `P2` | تلويث ملفات المستودع المتتبعة أثناء تشغيل الاختبارات | تمرير مسارات `tmp_path` إلى `ensure_self_signed_tls_cert` و`activate_or_rollback_release` و`security/audit.py` | `tests/test_stage_b_to_l_certification.py`, `security/audit.py` |
| `FND-032` | `P3` | عنصر `#rag-docs-list` في الواجهة لا يُحدَّث مطلقاً | جلب `GET /api/v1/documents` بالتوازي في `refreshMemoriesAndDocs()` وعرض أسماء المستندات المرفوعة | `ui/index.html` |
| `FND-034` | `P3` | مسارات `D:\NourAI` المطلقة المكتوبة بشكل ثابت | استبدال المسارات المطلقة بمسارات نسبية محمولة في `apply_review_decisions.py` و`release_and_lifecycle.py` و`README.md` و`docs/INSTALLATION_AND_OPERATIONS.md` | `reports/phase10/final_closure_v3/apply_review_decisions.py`, `README.md`, `docs/*` |
| `FND-035` | `P3` | استخدام `Function(...)` لحساب التعبيرات ونقص `ARIA` على النوافذ المنبثقة | استبدال `Function(...)` بمحلل حسابي عودي آمن (`safeEvaluateMath` / `safeCalcExpr`) وإضافة `role="dialog"` و`aria-modal` ودعم مفتاح `Escape` | `ui/index.html`, `nourai/web_search.py` |

---

## 3. نتائج تشغيل الاختبارات الفعلية (`Verified Test Execution`)

- **الأمر المنفّذ:**
  ```powershell
  D:\NourAI\.venv\Scripts\python.exe -m pytest -v -p no:cacheprovider --basetemp="<scratch>\pytest_final"
  ```
- **النتيجة قبل المرحلة الصفرية:** `262 collected: 250 passed, 11 failed, 1 skipped` (`Exit Code = 1`)
- **النتيجة بعد المرحلة الصفرية:** **`272 collected: 271 passed, 0 failed, 1 skipped in 48.32s` (`Exit Code = 0`, `0 warnings`)**
  - الاختبار الوحيد المتجاوز (`test_phase10_4_qnl_adapter.py::test_real_qnl_archive_and_metadata_csv_readonly_verification`) يتجاوز بشكل مشروع فقط عند غياب أرشيف `QNL` الخام متعدد المئات من الميجابايت المحجوب في `.gitignore`، بينما تعمل جميع اختبارات محول `QNL` الأخرى (`3/3`) بنجاح كامل.
  - أُضيفت `10` اختبارات انحدار أمني شاملة في `tests/test_phase0_security_regressions.py` واجتازت كلها (`10/10`) بما في ذلك `run_stage_h_api_and_ui_verification()` و`run_stage_i_security_verification()` وفحص `node --check` على الجافاسكربت ومطابقة `9/9` لبصمات `releases/v1.2.0/SHA256SUMS.txt`.
  - فحص `git status --short` بعد انتهاء الاختبارات أثبت عدم تعديل `releases/active_release.json` وعدم ترك أي ملفات مؤقتة داخل المستودع.

---

## 4. الجاهزية للمرحلة الأولى (`Phase 1 Readiness & Prerequisites`)

المستودع الآن نظيف ومحصّن أمنياً وجاهز للانتقال إلى **`Phase 1 (TASK-02 + TASK-03): تهيئة بنية Monorepo ومخطط وترحيلات PostgreSQL v1.3`** فور اعتماد المالك للقرارات المعمارية المعلقة وتوفير بيئة تشغيل `PostgreSQL 16` + `Redis 7` (إذ تبيّن من فحص النظام المضيف أن `docker` و`psql` غير مثبتين حالياً على جهاز Windows هذا).
