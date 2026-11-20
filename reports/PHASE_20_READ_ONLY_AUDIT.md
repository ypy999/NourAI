# PHASE 20 — تقرير التدقيق الأمني للقراءة فقط (Stage A: Read-Only Security Audit)

> **تاريخ التدقيق:** `2026-11-20` | **الفرع:** `dev/v3.7` (Checkpoint: `phase18-19-checkpoint` عند `c310e1b`) | **وضع الفحص:** قراءة فقط قبل أي تعديل كود.

---

## A1 — المصادقة وBearer Token (Authentication & Bearer Token)

1. **كيف يتم إنشاء Bearer Token حالياً؟**
   - في الخادم الخلفي (`api/backend.py` الأسطر `154–191`، الفئة `AuthManager`): يُنشأ توكن مخصص من جزأين (`<base64url_payload>.<hmac_sha256_hex>`) موقع بمفتاح الخادم `NOURAI_SECRET_KEY` (أو مفتاح عشوائي يُولَّد في الذاكرة عند غياب المتغير في السطر `487`).
   - في الواجهة (`ui/index.html` الأسطر `1506–1536`، الدالة `ensureAuthenticated()`):
     - عند الاتصال بالخادم المحلي: ترسل `POST /api/v1/auth/guest` بلا أي بيانات مصادقة (`body: {}`) فيقوم الخادم (`api/backend.py:844–861`) بإنشاء حساب ضيف عشوائي فوري وإصدار توكن Bearer.
     - عند العمل على استضافة ثابتة (`isStaticHosted` السطر `1508`) أو فشل الاتصال بالخادم (`activateServerlessFallback()` السطر `1486–1494`): تضبط الواجهة المتغير `authToken = "local-browser-session"` (سلسلة نصية ثابتة مضمنة في JavaScript!).
2. **أين يتم تخزينه؟**
   - في المتغير العام `let authToken = null;` (`ui/index.html:1299`)، وفي كوكي المتصفح غير المحمي برمجياً عبر `setCookie("nourai_token", authToken, 7)` (`ui/index.html:1531`)، بالإضافة إلى كوكي `HttpOnly` يضبطه الخادم (`api/backend.py:838, 857`).
3. **هل هو ثابت أو مضمّن في HTML/JavaScript؟ وهل يتشارك الزوار Token واحداً؟**
   - في وضع المتصفح بدون خادم، قيمة `"local-browser-session"` ثابتة ومشتركة بين جميع الزوار.
   - في وضع الخادم، رغم أن كل طلب `POST /api/v1/auth/guest` يولد `usr_<random>`، فإن أي زائر يستطيع استدعاء `/api/v1/auth/guest` بلا قيود هوية حقيقية (يحدها فقط IP rate limit بـ 30 حساباً/دقيقة) للحصول على عدد غير محدود من الهويات والتوكنات الجديدة!
4. **كيف يتحقق الخادم منه؟ وهل يمكن انتحال هوية مستخدم آخر؟**
   - يتحقق الخادم عبر `_authenticate(headers)` (`api/backend.py:610–623`) بفحص توقيع `HMAC-SHA256` ووقت الانتهاء `exp`.
   - **ثغرات المصادقة الحالية:**
     - لا يوجد تحقق من **Firebase ID Token** (`iss`, `aud`, `exp`, `sub`, وتوقيع JWT/JWKS الخاص بمشروع Firebase `ypyai-95ca7`).
     - إذا أُعيد تشغيل الخادم ولم يكن `NOURAI_SECRET_KEY` مضبوطاً بشكل ثابت، يتغير المفتاح السري أو إذا استُخدم مفتاح افتراضي ضعيف يمكن تزوير التوكنات.
     - فتح `/api/v1/auth/guest` يسمح بتوليد هويات وهمية لتجاوز حصص المستخدمين الفردية (`Sybil / Quota Bypass`).

---

## A2 — الحصص (`PerUserQuotaManager`)

تم فحص `PerUserQuotaManager` في `api/gateway.py` (الأسطر `68–104`):
1. **أين يُخزن العداد؟ وهل التخزين مؤقت أم دائم؟ وماذا يحدث بعد Restart؟**
   - يُخزن في قواميس Python داخل الذاكرة العشوائية فقط (`self._minute_hits: dict[str, list[float]]` و`self._daily_hits: dict[str, list[float]]` في السطرين `74–75`).
   - **التخزين مؤقت بالكامل (In-Memory Volatile):** عند إعادة تشغيل الخادم (Restart) أو إعادة نشر الحاوية على Render، **تُصفَّر جميع العدادات والحصص اليومية بالكامل (`100% Data Loss`)**.
2. **كيف يتم تحديد المستخدم؟ وهل يستطيع تغيير هويته لتجاوز الحصة؟**
   - يعتمد على `user_id` الممرر إلى `gateway.generate(..., user_id=claims["sub"])`. وبسبب فتح نقطة `/api/v1/auth/guest` دون مصادقة Firebase حقيقية، يستطيع أي مستخدم طلب توكن ضيف جديد في ثانية واحدة والحصول على `user_id` جديد بحصة يومية كاملة جديدة!
3. **القصور الإضافي في `PerUserQuotaManager`:**
   - لا يوجد حد للساعة (`hourly limit`).
   - لا يوجد سقف يومي عام للخادم (`GLOBAL_DAILY_CAP`)، مما يعني أن 1000 حساب ضيف يمكنهم استنزاف `200,000` طلب يومياً من مفاتيح الخادم.
   - لا يسجل استهلاك الـ `tokens` ولا يعيد قيمة `Retry-After` بالثواني.
   - ملاحظة حول Render (`render.yaml`): الخطة الحالية في `render.yaml` هي `plan: free`، ولا تحتوي على تعريف `disk:` (Persistent Disk). لذا فإن SQLite وحدها على Render Free Plan تكون دائمة عبر إعادة تشغيل العملية الواحدة محلياً، لكنها تُمسح عند إعادة بناء الحاوية على Render ما لم يُربط `Persistent Disk` أو قاعدة خارجية (`PostgreSQL / Redis`).

---

## A3 — سلسلة مزودي الذكاء الاصطناعي والتحكم في التكلفة

تم فحص `SecureAIGateway.PROVIDER_SPECS` و`generate()` في `api/gateway.py` (الأسطر `136–375`):
1. **الترتيب الفعلي للمزودين حالياً:**
   `1. gemini (gemini-2.0-flash)` ← `2. groq (llama-3.3-70b-versatile)` ← `3. openrouter (meta-llama/llama-3.1-8b-instruct:free)` ← `4. openai (gpt-4o-mini)` ← `5. pollinations (openai-fast)`.
2. **ثغرة التكلفة والمزودين المدفوعين:**
   - **نعم، يمكن الوصول تلقائياً إلى مزود مدفوع (`openai`) عند فشل المزود المجاني!** لا يوجد متغير `ALLOW_PAID_PROVIDERS=false` افتراضياً، ولا يوجد `Kill Switch`، ولا يوجد `PAID_DAILY_REQUEST_CAP` أو سقف تكلفة يومي (`PAID_DAILY_COST_USD_CAP`)، ولا يتم استخراج أو حساب `usage.total_tokens` والتكلفة التقديرية من استجابة المزود.

---

## A4 — سياسة أمان المحتوى (`Content-Security-Policy`)

تم فحص `api/backend.py`، `firebase.json`، و`ui/index.html`:
1. **`api/backend.py`:**
   - في `sec_headers` العامة (السطر `664`): `connect-src 'self' https:;`
   - في مسار `GET /` (السطر `700`): `connect-src 'self' https:;`
2. **`firebase.json` (السطر `19`):**
   - `connect-src 'self' https:;`
3. **`ui/index.html`:**
   - لا يحتوي على وسم `<meta http-equiv="Content-Security-Policy">`.
   - **هل الواجهة ما زالت تتصل مباشرة بمزودي الذكاء الاصطناعي؟**
     - نعم! في وضع `Serverless Fallback` داخل `ui/index.html` (الدالة `callCloudLLM` الأسطر `2512–2640` والدالة `generateBrowserReply` الأسطر `2564, 2579`)، ما تزال هناك استدعاءات `fetch()` مباشرة إلى `generativelanguage.googleapis.com`، `api.groq.com`، `openrouter.ai`، `api.openai.com`، و`text.pollinations.ai`، كما أن `connect-src 'self' https:` يسمح بالاتصال بأي نطاق HTTPS في العالم!

---

## A5 — تسريب الأسرار (Secret Leakage Audit)

تم فحص `api/gateway.py`، `api/backend.py`، `nourai/orchestrator.py`، `nourai/memory_and_rag.py`، و`ui/index.html`:
1. **نقاط النقص في أنماط `redact_secrets` و`contains_sensitive_secret` الحالية:**
   - الأنماط الحالية في `api/gateway.py:18` و`nourai/orchestrator.py:37` تغطي `AIza...`, `sk-...`, `gsk_...`, `Bearer ...`, و`password/api_key/كلمة المرور`، ولكنها **لا تغطي**:
     - مفاتيح **PEM Private Keys** (`-----BEGIN (?:RSA |EC |OPENSSH |PRIVATE )?KEY-----...`).
     - توكنات **JWT الكاملة** ذات الأجزاء الثلاثة (`eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}`) عندما ترد بدون كلمة `Bearer`.
     - ترويسة `Authorization: ...` بجميع أشكالها (`Basic`, `Digest`, `Token`, إلخ).
2. **فحص `SessionManager.append_turn` في `api/backend.py` (السطر `363`):**
   - يحفظ نص رسالة المستخدم ورد المساعد في جدول SQLite `prod_messages` وفي الذاكرة `sess["messages"]` **دون تمريرهما على `redact_secrets()`**! فلو أرسل المستخدم مفتاحاً سرياً أو JWT داخل رسالة المحادثة، يُحفظ السر كنص خام في جدول `prod_messages` في SQLite!
3. **فحص `LocalDocumentRAGStore.ingest_document` في `nourai/memory_and_rag.py` (السطر `252`):**
   - يطبق `sanitize_untrusted_text()` لمنع Prompt Injection، ولكنه **لا يطبق `redact_secrets()`**؛ فلو رفع المستخدم ملفاً يحتوي على مفتاح خاص أو `api_key=...`، يُحفظ السر داخل جدول `prod_rag_chunks` في SQLite.

---

## A6 — الاختبارات الحالية وتشخيص الفشل السابق

الأمر المنفذ فعلياً الآن:
`D:\NourAI\.venv\Scripts\python.exe -m pytest --collect-only -q -p no:cacheprovider --basetemp="..."`

- **العدد الفعلي للاختبارات المكتشفة:** **`493` عنصر اختبار** موزعة على **`67` ملف اختبار**.
- **فحص الاختبارين الفاشلين سابقاً (دون تعديلهما خلال التدقيق):**
  1. `tests/test_v31_upgrade.py` (السطر `137`):
     - الكود: `assert "Autonomous Control Center" in html_body`
     - السبب: ملف `ui/control_center.html` تم تعريب عنوانه وترويسته إلى `"JABRIX AI — مركز التحكم الذاتي"` خلال مرحلة إعادة تصميم الهوية العربية، بينما بقي الاختبار يبحث عن النص الإنجليزي القديم `"Autonomous Control Center"`.
  2. `tests/test_v32_upgrade.py` (السطر `65` والسطر `98`):
     - الكود في السطر `65`: `assert st_cc == 200 and "Control Center 2.0" in cc_html`
     - الكود في السطر `98`: `assert s_sum == 200 and p_sum["version"] == "3.2.0"`
     - السبب: تعريب `ui/control_center.html` أزال النص الإنجليزي `"Control Center 2.0"`، وترقية رقم إصدار المنظومة في `nourai/core/versioning.py` (`CURRENT_VERSION = "3.7.0"`) جعلت `/api/v3/control-center/summary` يعيد `"3.7.0"` بدلاً من `"3.2.0"`.
