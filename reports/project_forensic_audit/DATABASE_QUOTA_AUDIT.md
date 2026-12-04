# تدقيق قاعدة البيانات ونظام الحصص (`DATABASE_QUOTA_AUDIT.md`)

يفحص هذا التقرير طبقة قواعد البيانات الفعلية (`القسم 5.G`) ونظام الحصص (`القسم 5.H`) مقابل مخطط الكيانات والعلاقات (`ERD`) ومتطلبات **JEBREX AI v1.3**.

---

## 1. تدقيق قاعدة البيانات والمخطط الفعلي (`Database & Schema Audit`)

### 1.1 المقارنة الجوهرية بين `ERD` المطلوب والمخطط الفعلي
- **المطلوب في `JEBREX AI v1.3`:** قاعدة بيانات علائقية **`PostgreSQL`** مع تكرار عالي التوفر (`HA`)، واستعادة لنقطة زمنية (`PITR`)، ونظام ترحيل إصداري (`Migrations`)، وتجمع اتصالات (`Connection Pooling`)، وجداول أساسية تشمل: `users`, `oauth_accounts`, `sessions`, `token_rotations`, `conversations`, `messages`, `stream_events`, `quota_periods`, `quota_reservations`, `quota_ledger`, `outbox_events`, `usage_logs`, `audit_logs`, `security_incidents`.
- **الموجود فعلياً في المستودع:** قاعدة بيانات محلية **`SQLite 3.53.4`** بوضع `WAL` تحتوي على **8 جداول إنتاجية فقط** موزعة عبر 3 ملفات بايثون منفصلة:

| الجدول الفعلي | الملف والسطر | الأعمدة الفعلية | القيود والمفاتيح الأجنبية والفهارس |
|---|---|---|---|
| `prod_users` | `api/backend.py:54` و`production.py:44` | `user_id PK`, `username UNIQUE`, `salt`, `password_hash`, `role`, `created_at` | لا يوجد قيد `CHECK (role IN ('user','admin'))` |
| `prod_sessions` | `api/backend.py:236` و`production.py:52` | `session_id PK`, `user_id`, `language`, `created_at`, `title` | **لا يوجد `FOREIGN KEY(user_id)` ولا فهرس `INDEX` على `user_id`!** |
| `prod_messages` | `api/backend.py:243` و`production.py:59` | `id PK AUTOINCREMENT`, `session_id`, `role`, `content`, `created_at` | **لا يوجد `FOREIGN KEY(session_id)` مع `ON DELETE CASCADE` ولا فهرس على `session_id`!** |
| `prod_metrics` | `production.py:66` | `id PK AUTOINCREMENT`, `metric_name`, `metric_value`, `recorded_at` | بلا فهرس على `metric_name` أو `recorded_at`؛ ينمو بلا حدود |
| `prod_feedback` | `production.py:72` | `id PK AUTOINCREMENT`, `user_id`, `language`, `rating`, `comment`, `created_at` | بلا مفتاح أجنبي ولا قيد `CHECK (rating BETWEEN 1 AND 5)` |
| `prod_user_memories` | `memory_and_rag.py:117` | `memory_id PK`, `user_id`, `fact`, `created_at` | **لا يوجد مفتاح أجنبي ولا فهرس على `user_id`!** |
| `prod_rag_documents` | `memory_and_rag.py:193` | `doc_id PK`, `user_id`, `filename`, `chunk_count`, `created_at` | **لا يوجد مفتاح أجنبي ولا فهرس على `user_id`! ولا يُحذف عند حذف المستخدم!** |
| `prod_rag_chunks` | `memory_and_rag.py:200` | `id PK AUTOINCREMENT`, `doc_id`, `user_id`, `filename`, `chunk_index`, `content` | **لا يوجد مفتاح أجنبي ولا فهرس على `(user_id, doc_id)`!** |

*(توجد جداول `SQLite` إضافية خاصة بأدوات فحص نصوص التدريب فقط في `data/storage_manager.py` و`corpus/validation.py` ولا علاقة لها بتشغيل المنصة).*

### 1.2 المشاكل الحرجة في تصميم وتشغيل قاعدة البيانات (`FND-022`)
1. **انعدام المفاتيح الأجنبية (`Foreign Keys`) والفهارس الثانوية (`Indexes`):** على الرغم من كتابة `conn.execute("PRAGMA foreign_keys=ON")` في `production.py:37`، لا يحتوي أي جدول إنتاجي على عبارة `FOREIGN KEY (...) REFERENCES ...` أصلاً! كما أن `api/backend.py:44` و`memory_and_rag.py:107` لا يفعّلان حتى هذا الـ `PRAGMA`. كل استعلام `WHERE user_id = ?` أو `WHERE session_id = ?` ينفذ مسحاً كاملاً للجدول (`Full Table Scan`).
2. **تحميل قاعدة البيانات بالكامل إلى الذاكرة العشوائية عند الإقلاع (`N+1` + استنزاف `RAM`):**
   - في [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L256-L279)، تقوم `SessionManager._load_from_db()` بقراءة **جميع الجلسات** ثم تنفيذ استعلام `SELECT ... FROM prod_messages WHERE session_id = ?` منفصل لكل جلسة (`N+1 Queries`) والاحتفاظ بجميع رسائل جميع المستخدمين في قاموس بايثون `self._sessions` داخل الذاكرة!
3. **غياب تجمّع الاتصالات (`Connection Pooling`):** كل قراءة أو كتابة تفتح اتصال `sqlite3.connect()` جديداً من الصفر ثم تغلقه (`with closing(self._connect())`).
4. **غياب الترحيل الإصداري (`Migrations`):** لا توجد ملفات ترحيل رقمية متسلسلة؛ يوجد فقط فحص يدوي وحيد `PRAGMA table_info(prod_sessions)` لإضافة عمود `title` (`api/backend.py:252-254`).
5. **غياب حدود المعاملات العابرة للجداول (`Transaction Boundaries`):** حذف المستخدم في `DELETE /api/v1/users/me` (`api/backend.py:634-636`) يفتح 3 اتصالات مستقلة متفرقة، فإذا تعطلت العملية في المنتصف تبقى البيانات في حالة غير متسقة.
6. **النسخ الاحتياطي والاستعادة (`Backup & Recovery`):**
   - **الموجود والمُتحقَّق منه:** `ProductionDatabase.create_backup` و`restore_backup` (`production.py:90-135`) ينفذان نسخاً ذرياً عبر `sqlite3.Connection.backup` مع ملف `SHA-256` وفحص `PRAGMA integrity_check` (مختبر وناجح).
   - **المفقود:** لا يوجد تشفير للنسخ الاحتياطية، ولا نسخ خارج الموقع (`Offsite S3/GCS`)، ولا `PostgreSQL HA`، ولا استعادة لنقطة زمنية (`PITR`).

---

## 2. تدقيق نظام الحصص (`Quota System Audit — القسم 5.H`)

> **النتيجة القاطعة:** نظام الحصص المعتمد في مواصفات `JEBREX AI v1.3` **غير منفذ بالكامل (`0%` — `NOT_IMPLEMENTED` — `FND-008`)** في الفرع الحالي المفحوص (`HEAD = 65fd2cd`).

| عنصر نظام الحصص المطلوب | الحالة | التفصيل الجنائي |
|---|---|---|
| جدول `quota_periods` | `NOT_IMPLEMENTED` | غير موجود في الكود أو المخطط |
| جدول `quota_reservations` | `NOT_IMPLEMENTED` | غير موجود في الكود أو المخطط |
| جدول `quota_ledger` | `NOT_IMPLEMENTED` | غير موجود في الكود أو المخطط |
| الحقلان `used` و`reserved` | `NOT_IMPLEMENTED` | غير موجودين |
| القيد الصارم `used + reserved <= quota_limit` | `NOT_IMPLEMENTED` | غير موجود؛ يمكن لأي مستخدم استنزاف موارد النموذج والمزودين بلا سقف توكنات يومي أو شهري (فقط `RateLimiter` بـ 30 طلباً في الدقيقة في الذاكرة) |
| عملية الحجز المسبق الذري (`Reserve`) | `NOT_IMPLEMENTED` | غير موجودة |
| عملية التأكيد الذري (`Confirm`) ومعالجة تجاوز الحجز (`Actual > Reserved`) | `NOT_IMPLEMENTED` | غير موجودة |
| عملية التحرير عند الإلغاء أو الفشل (`Release`) | `NOT_IMPLEMENTED` | غير موجودة |
| عملية إنهاء صلاحية الحجوزات المعلقة ذرياً (`Expire`) | `NOT_IMPLEMENTED` | غير موجودة |
| الحجز المزدوج اليومي والشهري (`Daily + Monthly Reservations`) | `NOT_IMPLEMENTED` | غير موجود |
| حد الطلبات المتزامنة لكل مستخدم (`Concurrent Active Requests`) | `NOT_IMPLEMENTED` | غير موجود |
| عدم تكرار قيود الدفتر (`Idempotency` في `quota_ledger`) | `NOT_IMPLEMENTED` | غير موجود |
| التعديلات الإدارية الموثقة (`Admin Adjustments`) | `NOT_IMPLEMENTED` | غير موجودة |

### ملاحظة حول التحقق من القيد `used + reserved <= quota_limit`
بما أن جداول ومنطق الحصص غائبة كلياً (`0` أسطر كود في `HEAD`)، يتعذر تشغيل اختبار تكاملي لكود حصص غير موجود (`BLOCKED / NOT_IMPLEMENTED`). وقد تم توثيق التصميم الدقيق والاختبارات الذرية المتزامنة المطلوبة لبناء هذا النظام والتحقق منه في `REMAINING_WORK_PLAN.md` (`TASK-05`) وفي `GEMINI_4_CARBON_EXECUTION_PROMPT.md` (المرحلة 2).
