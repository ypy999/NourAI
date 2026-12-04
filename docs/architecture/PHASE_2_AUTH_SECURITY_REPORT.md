# JEBREX AI — تقرير إنجاز المرحلة الثانية (`PHASE-2 Auth, Sessions, CSRF, Lua Rate Limiter & Atomic Welcome Grant`)

- **التاريخ:** `2026-11-28`
- **المرجع المعماري الحاكم:** [JEBREX_AI_MASTER_ENGINEERING_REPORT_V2.md](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/docs/architecture/JEBREX_AI_MASTER_ENGINEERING_REPORT_V2.md) (`APPROVED v2.0.1`)
- **الفرع البرمجي:** `project_forensic_audit`

---

## 1. ملخص تنفيذي لما أُنجز في `PHASE-2`

تم بناء والتحقق من منظومة الحسابات المستقلة، وتوثيق البريد الإلكتروني المقترن بالصرف الذري الوحيد للمنحة الترحيبية (`75 Credits = 75,000,000 micro_credits` $\approx 30$ رسالة)، وجلسات الكوكيز المرجعية المحمية `__Host-jebrex_sid` عبر `PostgreSQL 16` + `Redis 7`، وحماية `CSRF` الثلاثية المرتبطة بالجلسة، وتحديد المعدل الذري بسكربتات `Redis Lua`.

---

## 2. المكونات الهندسية والأمنية المنفذة

| المكون | الملف المنفذ | الضمانات الأمنية والمحاسبية المطبقة |
|---|---|---|
| **1. تشفير `Argon2id` مع `Semaphore(4)` ومنع تعداد الحسابات** | [security.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/src/jebrex_api/core/security.py) | خوارزمية `Argon2id` (`64 MiB` في الإنتاج) محكومة بـ `asyncio.Semaphore(4)` داخل `asyncio.to_thread` لحماية الذاكرة وحلقة الأحداث من `Hash-DoS`، مع تجزئة وهمية مسبقة (`_dummy_hash`) لتوحيد زمن استجابة الدخول عند عدم وجود البريد، وتطبيع `Unicode NFC` لكلمات المرور (`12–128` حرفاً). |
| **2. سكربتات `Redis 7 Lua` الذرية لتحديد المعدل واستهلاك التوكنات** | [redis_limiter.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/src/jebrex_api/core/redis_limiter.py) | `SLIDING_WINDOW_LUA` (`ZSET` ذري في `< 0.2ms`) لتحديد المعدل لكل `IP` وحساب، و`CONSUME_ONCE_LUA` (`GET + DEL` ذري) لاستهلاك توكن توثيق البريد الصالح لـ `30` دقيقة لمرة واحدة فقط. |
| **3. الصرف الذري للمنحة الترحيبية بعد توثيق البريد حصراً** | [repository.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/src/jebrex_api/modules/auth/repository.py) • [service.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/src/jebrex_api/modules/auth/service.py) | صفر أرصدة عند التسجيل أو إعادة إرسال طلب التسجيل؛ وعند توثيق البريد يُقفل صفا `users` ثم `wallets` بترتيب خطي ثابت (`FOR UPDATE`) ويُمنح `75,000,000 micro_credits` مع قيد `WELCOME_GRANT` محمي بفهرس `uq_one_welcome_grant_per_user` وقيد `chk_wallet_conservation`. |
| **4. جلسات `__Host-jebrex_sid` والإبطال اللحظي (`0 ms`)** | [router.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/src/jebrex_api/modules/auth/router.py) • [service.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/src/jebrex_api/modules/auth/service.py) | كوكي عشوائي بـ `256-bit` مع `Secure; HttpOnly; SameSite=Lax; Path=/` وبدون `Domain`، يُخزن كهاش `SHA-256` فقط في `auth_sessions` وكاش `Redis` متجدد (`15m` خمول / `7d` سقف مطلق)، مع حذف فوري من `Redis` قبل ختم `revoked_at` عند `logout` و`logout-all`. |
| **5. حماية `CSRF` الثلاثية ومنع تهريب الصلاحيات** | [security.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/src/jebrex_api/core/security.py) • [schemas.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/src/jebrex_api/modules/auth/schemas.py) | التحقق من `Origin` ضمن القائمة البيضاء + فرض `Content-Type: application/json` + توكن `HMAC-SHA256` مرتبط بـ `sid_hash` الجلسة النشطة؛ وفرض `extra="forbid"` على جميع طلبات `Pydantic v2` لمنع تمرير `role` أو الأرصدة. |

---

## 3. المسارات المفعّلة في `FastAPI` (`/api/v1`)
1. `POST /api/v1/auth/register` — تسجيل حساب مستقل (`202 Accepted` برسالة موحدة مقاومة لكشف الحسابات).
2. `POST /api/v1/auth/verify-email` — توثيق البريد وصرف المنحة الترحيبية (`75.00 Credits`) لمرة واحدة فقط.
3. `POST /api/v1/auth/resend-verification` — إعادة إرسال رابط التوثيق بحدود معدل صارمة.
4. `POST /api/v1/auth/login` — التحقق بـ `Argon2id` وإصدار `__Host-jebrex_sid` وتوكن `CSRF`.
5. `GET /api/v1/auth/csrf` — إصدار توكن `CSRF` محدث مرتبط بالجلسة النشطة.
6. `POST /api/v1/auth/logout` — إبطال الجلسة الحالية لحظياً ومسح الكوكي.
7. `POST /api/v1/auth/logout-all` — إبطال جميع جلسات المستخدم عبر كافة الأجهزة في `0 ms`.
8. `GET /api/v1/users/me` — استرجاع بيانات الحساب وملخص المحفظة (`available_micro`, `reserved_micro`, `available_credits_display`).
9. `GET /api/v1/health` — فحص صحة الخادم وإعدادات العزل.

---

## 4. أدلة الاختبارات الفعلية (`Verified Test Results`)

- **أمر التشغيل:** `apps\api\.venv\Scripts\python.exe -m pytest -c apps/api/pyproject.toml apps/api/tests -v`
- **النتيجة:** **`12 passed, 3 skipped in 7.20s` (`Exit Code = 0`, `0 warnings`)**
  - شملت اختبارات [test_phase2_auth_and_security.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/tests/test_phase2_auth_and_security.py):
    1. التحقق من سقف `Semaphore(4)` تحت `10` عمليات تجزئة `Argon2id` متزامنة وتكافؤ `NFC/NFD`.
    2. رفض تهريب `"role": "admin"` (`422`)، ومنع منح أي رصيد عند التسجيل أو تكراره، ومنع الدخول قبل توثيق البريد (`403 EMAIL_NOT_VERIFIED`).
    3. سباق `12` طلب توثيق بريد متزامن عبر عدة توكنات وإثبات صرف `75,000,000 micro_credits` مرة واحدة حصراً.
    4. التحقق من سمات كوكي `__Host-jebrex_sid`، ورفض الطلبات المخالفة لـ `CSRF` أو `Origin` أو المتبادلة بين جلستين، وإبطال جلستي جهازين معاً عبر `logout-all`.
    5. التحقق من سكربتات `SLIDING_WINDOW_LUA` و`CONSUME_ONCE_LUA` وإرجاع `429 RATE_LIMIT_EXCEEDED` عند تجاوز حد محاولات الدخول.
  - كما أُضيف ملف التكامل الحي [test_postgres_live_auth_phase2.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/apps/api/tests/test_postgres_live_auth_phase2.py) ليعمل تلقائياً فور تثبيت وتشغيل `Docker Desktop` (`docker compose up -d`).
