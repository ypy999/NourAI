# JEBREX AI — الوثيقة الهندسية المرجعية النهائية (`Master Engineering Architecture Report v2.0`)

- **حالة الوثيقة:** **معتمدة رسمياً من مالك المشروع والحكم النهائي كمرجع هندسي للمرحلة الأولى (`APPROVED v2.0.1`)**
- **نوع المنصة:** منصة ذكاء اصطناعي مستقلة تملك وتشغّل نماذجها الخاصة وتعمل بنظام محفظة وأرصدة (`Credits`) داخلي مستقل عن بوابات الدفع
- **السعة المستهدفة:** `10,000` زائر يومياً (`<= 50` مستخدماً نشطاً متزامناً عند الإطلاق، مع مسار توسع مختبر إلى `200` و`500` متزامن)
- **اللغات المدعومة أصلياً:** العربية (`RTL`)، الإنجليزية (`LTR`)، الفرنسية (`LTR`)

> [!NOTE]
> **الركائز الست الإلزامية الموثقة في هذا المرجع (بموجب قرار الاعتماد):**
> 1. **استقلالية تشغيل النماذج والاستدلال** خلف بوابة `AI Inference Gateway` معزولة (`القسمان 7 و8`).
> 2. **دفتر أرصدة مالي غير قابل للتلاعب** بـ `BIGINT micro_credits` وزنادات منع التعديل (`القسمان 4 و6`).
> 3. **نظام محاسبة دقيق للتوكنات** مع القسمة السقفية وعدالة التوكنات العربية (`الأقسام 6 و7 و8`).
> 4. **حماية الجلسات ومفاتيح الاتصال الداخلية** عبر كوكيز `__Host-` و`mTLS 1.3 + HMAC-SHA256` (`القسمان 5 و11`).
> 5. **قابلية التوسع إلى `10,000` زائر يومياً** وفق قانون ليتل ومصفوفة `50 / 200 / 500` متزامن (`القسم 12`).
> 6. **اختبارات استعادة البث والعمليات المالية والنسخ الاحتياطي** في بيئة معزولة عن بيانات الإنتاج (`القسمان 13 و14`).

---

## 1. القرار المعماري النهائي (`Final Architectural Decision`)

تُبنى منصة **JEBREX AI** وفق نمط **المونوليث المعياري المقترن ببوابة استدلال معزولة فيزيائياً (`Modular Monolith Control Plane + Isolated AI Inference Plane`)**:

1. **طبقة تجربة المستخدم (`Web & BFF Layer`):** تطبيق `Next.js 15 (App Router)` بلغة `TypeScript Strict` و`Tailwind CSS`، يدعم `RTL/LTR` الأصيل ويعمل خلف نفس النطاق الأساسي مع الخادم الخلفي لتأمين كوكيز الجلسات من الطرف الأول (`First-Party __Host- Cookies`).
2. **طبقة التحكم والأعمال (`Application Control Plane`):** خادم **`Python 3.12 + FastAPI Modular Monolith`** مقسم إلى `7` نطاقات داخلية معزولة بواجهات صارمة (`auth`, `users`, `billing`, `subscriptions`, `chat`, `models_catalog`, `audit`) فوق **`PostgreSQL 16`** (مصدر الحقيقة المحاسبي الوحيد بضمانات `ACID`) و**`Redis 7`** (لتحديد المعدل الذري، وكاش الجلسات، ومخزن إعادة بث `SSE` المؤقت، ومهام `Arq` الخلفية الخفيفة).
3. **طبقة تشغيل النماذج الخاصة (`AI Inference Plane`):** شبكة داخلية معزولة تماماً عن الإنترنت العام تبدأ بـ **`AI Inference Gateway`** موحدة (متوافقة مع عقد OpenAI الداخلي ومحمية بـ `mTLS + HMAC`) توجه الطلبات إلى:
   - **مجمع نماذج الإنتاج مفتوحة الوزن (`SGLang / vLLM GPU Pool`):** لتشغيل نماذج المنصة الرئيسية (`Qwen2.5 / Qwen3` بأحجام `14B` و`32B` بترخيص `Apache-2.0` التجاري ودقة `FP8 / AWQ`).
   - **عامل النماذج المخصصة (`Custom PyTorch Worker`):** يغلّف حزم بايثون المُحققة الموجودة في المستودع (`tokenizer/`, `model/`, `inference/`) كمسار أبحاث وتطوير ومصنفات مساعدة سريعة دون تلويث ذاكرة `GPU` الرئيسية.

> [!IMPORTANT]
> **القاعدة الحاكمة المعتمدة من الحكم النهائي:** يُحظر البدء بـ `Microservices` موزعة لطبقة الحسابات والرصيد والمحادثات؛ لأن فصل المحفظة عن المحادثات عبر الشبكة يخلق ثغرات سباق مالي (`TOCTOU`) وتعقيد معاملات موزعة (`Saga/2PC`) بلا أي مكسب أدائي، إذ يقع `> 98%` من ثقل الحوسبة داخل مصفوفات الاستدلال في طبقة الـ `GPU` التي عُزلت بالفعل فيزيائياً.

---

## 2. مخطط البنية التقنية الشاملة (`System Architecture Diagram`)

```mermaid
flowchart TB
    subgraph Client["طبقة المستخدمين (Browser / Mobile Web — 10,000 زائر يومياً)"]
        UI["Next.js 15 App Router + TypeScript + Tailwind CSS<br/>(RTL/LTR • Safe Markdown • Draft Vault • SSE Reader)"]
    end

    subgraph Edge["طبقة الحافة والحماية (Reverse Proxy / TLS 1.3)"]
        Proxy["Nginx / Caddy / Cloudflare<br/>TLS 1.3 • Turnstile • Body Cap 32KB • proxy_buffering off"]
    end

    subgraph ControlPlane["طبقة التحكم والأعمال — Python 3.12 + FastAPI Modular Monolith"]
        direction TB
        AuthMod["وحدة الحسابات والجلسات<br/>(Argon2id + __Host- Session + CSRF)"]
        WalletMod["وحدة المحفظة والأرصدة<br/>(Two-Phase Reserve/Settle • micro_credits)"]
        ChatMod["وحدة المحادثات وبث SSE<br/>(3-Way Settlement • Last-Event-ID)"]
        CatalogMod["وحدة النماذج والقياس<br/>(Pricing • Fertility Weight • Usage)"]
        AuditMod["وحدة التدقيق والاشتراكات<br/>(Immutable Audit • Subscriptions)"]
        Reaper["عامل الخلفية الخفيف (Arq Worker)<br/>Orphan Reservation Reaper (30s) + Email"]
    end

    subgraph DataLayer["طبقة البيانات والذاكرة السريعة"]
        PG[("PostgreSQL 16 (+ PgBouncer)<br/>ACID Wallets • Immutable Ledger • Conversations")]
        RD[("Redis 7<br/>Lua Rate Limits • Session Cache • 90s SSE Ring Buffer")]
        Backup[("Offsite Encrypted Object Storage<br/>pgBackRest Continuous WAL / PITR")]
    end

    subgraph InferencePlane["طبقة الذكاء الاصطناعي المعزولة (Private WireGuard / VPC — mTLS + HMAC)"]
        GW["AI Inference Gateway<br/>Model Router • Usage Meter • Token Caps • Queue Backpressure • Fast Abort"]
        GPU1["Production LLM Engine A (SGLang / vLLM)<br/>Model A: Qwen2.5/3-14B-Instruct (FP8)"]
        GPU2["Production LLM Engine B (SGLang / vLLM)<br/>Model B: Qwen2.5/3-32B-Instruct (AWQ / FP8)"]
        CustomPy["Custom PyTorch Worker (jebrex-ml-core)<br/>Repo Pre-LN GPT (4.87M / 25.6M) — R&D / Auxiliary"]
    end

    subgraph Observability["طبقة المراقبة والتتبع"]
        OTel["OpenTelemetry + Prometheus + DCGM GPU Exporter + Grafana"]
    end

    UI <-->|"HTTPS + SSE + HttpOnly Cookie"| Proxy
    Proxy <--> ControlPlane
    AuthMod & WalletMod & ChatMod & CatalogMod & AuditMod <--> PG
    AuthMod & ChatMod & Reaper <--> RD
    Reaper <--> PG
    PG -.->|"Continuous WAL Archive"| Backup
    ChatMod <-->|"Internal mTLS + HMAC Stream / Abort"| GW
    GW <--> GPU1
    GW <--> GPU2
    GW <--> CustomPy
    ControlPlane & GW & GPU1 & GPU2 -.-> OTel
```

---

## 3. التقنيات المعتمدة وأسباب اختيارها (`Approved Tech Stack & Justifications`)

| الطبقة | التقنية المعتمدة | التبرير الهندسي المدعوم بالأدلة | البديل المستبعد وسبب استبعاده |
|---|---|---|---|
| **الواجهة الأمامية** | `Next.js 15 (App Router)` + `TypeScript Strict` + `Tailwind CSS` | دعم أصيل لـ `Server Components`، وتوجيه اللغات `ar/en/fr`، وعزل الحالة التفاعلية لبث `SSE` مع فحص أنواع صارم يمنع أخطاء وقت التشغيل (`FND-006`). | الواجهة الأحادية بـ Vanilla HTML/JS (`3,074` سطراً بلا فحص أنواع وأدت إلى `XSS` و`ReferenceError`). |
| **الخادم الخلفي** | `Python 3.12` + `FastAPI` + `Pydantic v2` + `Uvicorn` | تكامل أصيل مع منظومة المُرمِّزات (`Rust tokenizers` و`ByteTokenizer`) لحساب التوكنات قبل الاستدلال في `< 0.3ms` دون ازدواجية لغوية، مع التحقق الصارم بـ `pydantic-core` وتوليد `OpenAPI 3.1`. | `Node.js/Express` (يفرض ازدواجية المُرمِّزات أو نداء شبكي إضافي ويفرّط في `271` اختبار بايثون قائم). |
| **قاعدة البيانات والـ ORM** | `PostgreSQL 16` + `SQLAlchemy 2.0 Async (asyncpg)` + `Alembic` | قفل صفي ذري سريع (`SELECT ... FOR UPDATE` في `< 0.5ms`)، قيود `CHECK` معقدة لقانون حفظ الرصيد، وزنادات `TRIGGER` تفرض عدم قابلية التعديل لدفتر الأستاذ، مع هجرات محكومة بالإصدارات. | `SQLite` (قفل ملف كامل ينهار مع التزامن) أو `NoSQL` (ضعف ضمانات القيود المحاسبية العلائقية). |
| **التخزين المؤقت والمعدل** | `Redis 7` (مع سكربتات `Lua` ذرية) | تنفيذ خوارزميات تحديد المعدل وسقوف التزامن في `< 0.2ms`، وتخزين نافذة إعادة بث `SSE` العابرة (`90s`)، وكاش قراءة الجلسات. | استخدام `Redis` كمحفظة أرصدة أساسية (رُفض بفيتو أمني لخطر فقدان قيود مالية عند الأعطال). |
| **المهام الخلفية** | `Arq` (عامل بايثون غير متزامن فوق `Redis 7`)، والترقية لـ `Celery` فقط عند الحاجة المستقبلية | يشترك مباشرة في نماذج `SQLAlchemy Async` وحلقة `asyncio` لتشغيل حصّاد الحجوزات اليتيمة (`Reaper`) وإرسال البريد باستهلاك ذاكرة `< 80MB`. | `Celery + RabbitMQ` منذ اليوم الأول (عبء تشغيلي غير مبرر لمهام خفيفة قبل وجود معالجة ملفات ضخمة). |
| **تشغيل نماذج الإنتاج** | **`SGLang`** (خيار أول لعائلة `Qwen`) مع ملف تشغيل جاهز لـ **`vLLM v1`** | تتفوق `RadixAttention` في `SGLang` بخفض `TTFT` بنسبة `20%–40%` في المحادثات متعددة الأدوار بفضل إعادة استخدام كاش البادئات تلقائياً، بينما يمنح التوافق مع عقد OpenAI حرية التبديل لـ `vLLM` في دقائق. | `HuggingFace Transformers generate()` الخام أو حلقة `inference/engine.py` الحالية للتوليد الرئيسي (بطء `5x–10x` وغياب `Paged KV-Cache`). |
| **المراقبة والتتبع** | `OpenTelemetry` + `Prometheus` + `Grafana` + `NVIDIA DCGM` + `structlog` | ربط أثر الطلب (`trace_id`) من المتصفح عبر `FastAPI` وحتى زمن انتظار الـ `GPU` واستهلاك `VRAM` لكل نموذج، بتكلفة تراخيص `$0`. | المنصات المغلقة باهظة التكلفة عند ارتفاع حجم سجلات البث. |

---

## 4. مخطط قاعدة البيانات والعلاقات (`PostgreSQL 16 Database Schema & ERD`)

### 4.1 مخطط العلاقات (`Entity-Relationship Diagram`)

```mermaid
erDiagram
    users ||--|| wallets : "1:1 owns"
    users ||--o{ auth_sessions : "has active"
    users ||--o{ subscriptions : "subscribes"
    users ||--o{ payment_intents : "initiates topup"
    users ||--o{ voucher_redemptions : "redeems"
    users ||--o{ conversations : "creates"
    users ||--o{ audit_logs : "actor"
    credit_vouchers ||--o{ voucher_redemptions : "tracks usage"
    wallets ||--o{ credit_reservations : "holds"
    wallets ||--o{ credit_transactions : "immutable ledger"
    credit_reservations ||--o| credit_transactions : "settles into"
    payment_intents ||--o| credit_transactions : "credits upon webhook"
    voucher_redemptions ||--|| credit_transactions : "grants voucher credits"
    ai_models ||--o{ conversations : "default model"
    conversations ||--o{ messages : "contains"
    credit_reservations ||--o| messages : "funds assistant reply"
    messages ||--o| model_usage : "meters"
    ai_models ||--o{ model_usage : "tracks telemetry"
```

### 4.2 التصميم الموحّد للجداول الـ 13 وقيود النزاهة الصارمة
يعتمد المخطط الموحّد الجداول العشرة الأساسية + جدول الجلسات الأمنية `auth_sessions` + جدولي القسائم القابلة للإدارة والإلغاء (`credit_vouchers` و`voucher_redemptions`) + جدول نوايا الدفع المعزول عن المزود (`payment_intents`):

| الجدول | المفتاح الأساسي | أهم الأعمدة والقيود الحاسمة (`Hard Invariants`) | سياسة الحذف (`FK Policy`) |
|---|---|---|---|
| `users` | `id UUID (v7)` | `email_normalized UNIQUE`, `password_hash` (`Argon2id`), `role CHECK IN ('user','admin')`, `status CHECK IN ('ACTIVE','SUSPENDED','DELETED')`, `email_verified_at` | حذف منطقي/تعمية عند طلب الحذف لحفظ توازن الدفتر المالي |
| `auth_sessions` | `id UUID` | `user_id`, `sid_hash CHAR(64) UNIQUE` (`SHA-256` للتوكن المعتم — لا يُخزن الخام أبداً)، `ip_hmac`, `expires_at`, `idle_expires_at`, `revoked_at` | `ON DELETE CASCADE` |
| `wallets` | `user_id UUID` | `available_micro BIGINT >= 0`, `reserved_micro BIGINT >= 0`, `lifetime_credited_micro`, `lifetime_refunded_micro`, `lifetime_debited_micro`, `is_frozen BOOL`, **`CONSTRAINT chk_wallet_conservation`** | `ON DELETE RESTRICT` |
| `credit_reservations` | `id UUID` | `user_id`, `conversation_id`, `ai_model_id`, `stream_id UUID UNIQUE`, `idempotency_key`, `request_hash CHAR(64)`, `status IN ('RESERVED','SETTLED','RELEASED','EXPIRED')`, `reserved_micro > 0`, `settled_micro <= reserved_micro`, `expires_at`, `UNIQUE(user_id, idempotency_key)` + زناد منع تعديل الحالة النهائية | `ON DELETE RESTRICT` |
| `credit_transactions` | `id UUID` | `user_id`, `reservation_id`, `subscription_id`, `parent_tx_id`, `direction IN ('CREDIT','DEBIT')`, `tx_type`, `amount_micro > 0`, `balance_after_micro >= 0`, `idempotency_key UNIQUE`, فهرس فريد `uq_one_debit_per_reservation` + **زناد `BEFORE UPDATE OR DELETE` يرفض أي تعديل أو حذف** | `ON DELETE RESTRICT` (Append-Only) |
| `ai_models` | `id UUID` | `slug UNIQUE`, `engine_type IN ('sglang','vllm','custom_pytorch')`, `context_length`, `max_output_tokens`, `input_micro_per_1k`, `output_micro_per_1k`, `arabic_token_weight NUMERIC(4,3) DEFAULT 1.000`, `is_active` | `ON DELETE RESTRICT` |
| `conversations` | `id UUID` | `user_id`, `ai_model_id`, `title`, `message_count`, `last_message_at`, `deleted_at`؛ فهرس `(user_id, last_message_at DESC, id DESC) WHERE deleted_at IS NULL` | `ON DELETE RESTRICT` |
| `messages` | `id UUID` | `conversation_id`, `user_id`, `ai_model_id`, `reservation_id`, `role IN ('system','user','assistant')`, `status IN ('STREAMING','COMPLETED','PARTIAL_STOPPED','FAILED')`, `content`, `prompt_tokens`, `completion_tokens`, `finish_reason` | `ON DELETE RESTRICT` |
| `model_usage` | `id UUID` | `user_id`, `conversation_id`, `message_id UNIQUE`, `ai_model_id`, `reservation_id UNIQUE`, `prompt_tokens`, `completion_tokens`, `settled_micro`, `queue_wait_ms`, `ttft_ms`, `total_latency_ms`, `tokens_per_second`, `worker_node` | `ON DELETE RESTRICT` |
| `subscriptions` | `id UUID` | `user_id`, `plan_code`, `status`, `monthly_grant_micro`, `max_concurrent_streams SMALLINT DEFAULT 2`, `current_period_start/end`, `idempotency_key UNIQUE` + فهرس فريد لاشتراك نشط وحيد لكل مستخدم | `ON DELETE RESTRICT` |
| `credit_vouchers` | `id UUID` | `code_hash CHAR(64) UNIQUE`, `code_prefix VARCHAR(16)`, `credit_amount_micro BIGINT > 0`, `max_redemptions INT >= 1`, `redeemed_count INT CHECK (redeemed_count <= max_redemptions)`, `status IN ('ACTIVE','REVOKED','EXHAUSTED','EXPIRED')`, `expires_at`, `created_by_user_id`, `revoked_by_user_id`, `revoked_at`, `revoke_reason` | `ON DELETE RESTRICT` |
| `voucher_redemptions` | `id UUID` | `voucher_id`, `user_id`, `credit_transaction_id UNIQUE`, `idempotency_key`, `redeemed_at`؛ مع قيد `UNIQUE(voucher_id, user_id)` و`UNIQUE(user_id, idempotency_key)` | `ON DELETE RESTRICT` |
| `payment_intents` | `id UUID` | `user_id`, `provider_code` (`'moyasar'`, `'tap'`, `'stripe'`, إلخ — مفصول تماماً عن الدفتر)، `provider_reference`, `country_code CHAR(2)`, `currency_code CHAR(3)`, `amount_minor BIGINT > 0`, `credits_micro BIGINT > 0`, `status IN ('CREATED','AUTHORIZED','CAPTURED','FAILED','CANCELED','REFUNDED')`, `idempotency_key UNIQUE` | `ON DELETE RESTRICT` |
| `audit_logs` | `id UUID` | `actor_user_id`, `actor_role`, `action`, `target_type`, `target_id`, `request_id`, `ip_hmac`, `metadata JSONB`, `created_at` (مفهرس بـ `BRIN`) + **زناد منع التعديل والحذف** | `ON DELETE SET NULL` للمنفّذ |

---

## 5. تصميم نظام الحسابات والمصادقة (`User Accounts & Session Architecture`)

1. **التسجيل المستقل ومقاومة تعداد الحسابات (`Anti-Enumeration Registration`):**
   - يسجل المستخدم عبر البريد الإلكتروني وكلمة مرور (`12–128` حرفاً مفحوصة بتطبيع Unicode `NFC`).
   - تُجزّأ كلمة المرور حصراً بخوارزمية **`Argon2id`** (`memory_cost=64 MiB`, `time_cost=3`, `parallelism=2`) داخل مجمع خيوط محكوم بـ **`asyncio.Semaphore(4)`** لمنع هجمات استنزاف الذاكرة (`Hash-DoS`) عن تعطيل حلقة أحداث `FastAPI`.
   - يعيد مسار التسجيل نفس الرسالة والزمن سواء كان البريد جديداً أو مسجلاً مسبقاً، ويُمنع منح الرصيد المجاني الترحيبي (`SIGNUP_BONUS`) إلا بعد نقر رابط تفعيل البريد (`email_verified_at IS NOT NULL` بتوكن عشوائي صالح لـ `30` دقيقة يُستهلك ذرياً لمرة واحدة) واجتياز فحص `Cloudflare Turnstile`.
2. **الجلسات المحمية والإبطال اللحظي (`Zero-Latency Revocation`):**
   - يصدر الخادم كوكي جلسة مرجعي **`__Host-jebrex_sid`** بـ `256-bit` عشوائية صافية مع سمات `Path=/; Secure; HttpOnly; SameSite=Lax`.
   - يُحفظ `SHA256(raw_sid)` فقط في جدول `auth_sessions` وفي `Redis` (`TTL = 15 min` متجدد مع النشاط، وسقف مطلق `7` أيام).
   - عند تسجيل الخروج، أو تغيير كلمة المرور، أو تجميد الحساب، تُحذف الجلسة من `Redis` وتُختم بـ `revoked_at` في `PostgreSQL` ليصبح الإبطال نافذاً خلال **`0 ms`** على كافة المسارات.
3. **حماية الصلاحيات ومنع التلاعب:**
   - جميع مخططات `Pydantic v2` تضبط `extra="forbid"`، ولا يوجد حقل `role` أو `balance` في أي طلب عام؛ يُزرع `role="user"` برمجياً في الخادم، ولا تُمنح صلاحية `admin` إلا بأمر إداري داخلي مسجل في `audit_logs`.

---

## 6. تصميم محفظة `Credits` وآلة التسوية المالية (`Wallet & Immutable Credits Ledger`)

### 6.1 وحدة القياس وقانون حفظ الرصيد
- **وحدة التخزين الداخلية:** `micro_credits BIGINT` حيث **`1 Credit = 1,000,000 micro_credits`** (يُعرض في الواجهة كـ `Credits` مقربة لمنزلتين مثل `1,000.00` كريدت ترحيبي).
- **معادلة التسعير الصحيحة المانعة للكسور الصفرية:**
  $$\text{cost\_micro} = \left\lceil \frac{\text{effective\_tokens} \times \text{rate\_micro\_per\_1k}}{1000} \right\rceil = \lfloor (\text{effective\_tokens} \times \text{rate\_micro\_per\_1k} + 999) / 1000 \rfloor$$
- **معادلة حفظ الطاقة المالية داخل `PostgreSQL`:**
  $$\texttt{available\_micro} + \texttt{reserved\_micro} \equiv \texttt{lifetime\_credited\_micro} + \texttt{lifetime\_refunded\_micro} - \texttt{lifetime\_debited\_micro}$$
  أي خلل برمجي يحاول خلق أو إتلاف ميكرو-كريدت واحد خارج هذه المعادلة يُرفض تلقائياً من محرك `PostgreSQL` بـ `IntegrityError`!

### 6.2 بروتوكول المراحل الثلاث بدون احتجاز اتصالات قاعدة البيانات (`Lock-Free Streaming Lifecycle`)

```mermaid
sequenceDiagram
    autonumber
    participant UI as Next.js Client
    participant API as FastAPI Monolith
    participant PG as PostgreSQL 16
    participant RD as Redis 7
    participant GW as AI Inference Gateway

    UI->>API: POST /api/v1/conversations/{id}/messages/stream<br/>(Idempotency-Key: UUID)
    API->>RD: Check Rate Limit & Active Streams (<= 2)
    API->>PG: BEGIN Tx1 (< 3ms): SELECT wallet FOR UPDATE<br/>Verify Idempotency & Balance >= worst_case_micro<br/>Move worst_case_micro: available -> reserved<br/>INSERT credit_reservation (RESERVED, TTL=120s) + user msg<br/>COMMIT & RELEASE DB CONNECTION!
    API-->>UI: SSE event: reservation {reserved_credits, available_after}
    API->>GW: mTLS + HMAC Stream Request (max_tokens capped)
    loop Every Generated Token Chunk
        GW-->>API: Token delta
        API->>RD: Append to 90s SSE Ring Buffer + Update token counter
        API-->>UI: SSE id: seq | event: token {delta}
    end
    Note over API,PG: On Complete OR User Stop OR Server 5xx (finally block):
    API->>PG: BEGIN Tx2 (< 3ms): SELECT wallet FOR UPDATE<br/>SELECT reservation FOR UPDATE WHERE status='RESERVED'<br/>Compute settled_micro (0 on 5xx; actual on Complete/Stop)<br/>Refund unused (reserved - settled) -> available_micro<br/>INSERT immutable credit_transaction + model_usage + message<br/>COMMIT!
    API-->>UI: SSE event: usage_settled {settled_credits, refunded_credits, balance}
```

### 6.3 عقد التسوية ثلاثي الحالات عند الانقطاع (`3-Way Interruption Contract`)
1. **انقطاع شبكة عابر لدى المستخدم (`< 30` ثانية):** يعيد المتصفح الاتصال تلقائياً مرسلاً `Last-Event-ID: <seq>` ونفس `Idempotency-Key`؛ يضخ `FastAPI` التوكنات الفائتة من `Redis Ring Buffer` ويكمل البث الحي تحت نفس الحجز دون أي خصم إضافي.
2. **إيقاف متعمد من المستخدم (`Stop`) أو هجران الاتصال (`> 30` ثانية) بعد توليد `>= 1` توكن:** يرسل `FastAPI` إشارة إلغاء فورية لبوابة الـ `GPU`، ويحفظ الجزء المتولد في المحادثة (`PARTIAL_STOPPED`)، ويسوي الرصيد **فقط على التوكنات المتولدة فعلياً** ويعيد باقي الحجز فوراً للمحفظة.
3. **عطل داخلي في المنصة أو الـ `GPU` (`5xx` قبل اكتمال الإجابة):** قاعدة **عدم تغريم المستخدم عن أعطال المنصة (`Zero-Fault Billing`)** — يُحرَّر `100%` من الحجز (`RELEASED`, `settled_micro = 0`) وتبقى مسودة المستخدم محفوظة لإعادة المحاولة.
4. **انهيار خادم `FastAPI` نفسه (`SIGKILL / Power Loss`):** يلتقط عامل `Reaper` في `Arq` كل `30` ثانية الحجوزات التي انتهت صلاحيتها (`expires_at < NOW()`) ويسويها أو يحررها ذرياً لضمان **صفر أرصدة معلقة للأبد**.

### 6.4 السياسات المعتمدة للمنحة الترحيبية، قسائم الشحن، وبوابات الدفع
1. **ضمان عدم تكرار المنحة الترحيبية مطلقاً (`30` رسالة لمرة واحدة بعد توثيق البريد):**
   - تبلغ المنحة الترحيبية الافتراضية `75,000,000 micro_credits` (`75 Credits` $\approx 30$ رسالة كاملة على `jebrex-flash`).
   - لا تُمنح عند إرسال نموذج التسجيل (`/register`) مهما أُعيد إرسال الطلب؛ بل تُصرف حصراً عند توثيق البريد الإلكتروني لأول مرة عبر قفل صف المستخدم والمحفظة مع **فهرس فريد جزئي صارم في `PostgreSQL`**:
     `CREATE UNIQUE INDEX uq_one_welcome_grant_per_user ON credit_transactions(user_id) WHERE tx_type = 'WELCOME_GRANT';`
     بحيث يستحيل فيزيائياً منح الرصيد الترحيبي مرتين لنفس المستخدم حتى لو أُعيد إرسال طلب التسجيل أو التوثيق `100` مرة متزامنة.
2. **نظام قسائم الشحن القابلة للإدارة والإلغاء (`Manageable & Revocable Vouchers`):**
   - تُخزَّن القسائم كهاش `SHA-256` فقط (`code_hash`) في جدول `credit_vouchers` مع صلاحيات RBAC إدارية مخصصة (`vouchers:create`, `vouchers:revoke`, `vouchers:inspect`) وتسجيل إلزامي في `audit_logs`.
   - الإلغاء الإداري (`status = 'REVOKED'`) يوقف فوراً أي استرداد جديد للقسيمة بقفل `FOR UPDATE` ذري، مع إمكانية استرداد الأرصدة غير المستهلكة عند إساءة الاستخدام (`ADMIN_CLAWBACK_DEBIT`).
3. **سياسة الإطلاق المجاني بالرصيد وتأجيل بوابات الدفع (`Free-Credits First, Pluggable Payments Later`):**
   - **قرار الإطلاق الحالي المعتمد من المالك:** تنطلق المنصة بوضع **`BILLING_MODE=free_credits`** (`ACTIVE_PAYMENT_PROVIDER=none`)؛ حيث يحصل المستخدمون على رصيد مجاني ترحيبي (`75.00 Credits`) بعد توثيق البريد، مع إمكانية توزيع رصيد مجاني إضافي عبر قسائم الشحن (`credit_vouchers`)، دون تفعيل أي بوابة دفع إلكتروني حالياً (`POST /api/v1/wallet/checkout` يعيد `503 PAYMENT_CHECKOUT_DEFERRED`).
   - لا يحتوي جدولا `wallets` و`credit_transactions` على أي عمود خاص بمزود دفع بعينه؛ وعند الرغبة بإضافة الدفع مستقبلاً، تتكامل بوابات الدفع (`Moyasar` أو `Tap Payments`) فوراً عبر `PaymentGatewayAdapter` وجدول `payment_intents` بتبديل إعداد البيئة فقط دون المساس بالدفتر المالي أو كود المحادثات.
   - يُعطى الأولوية مستقبلاً للسوق السعودي والخليجي لبوابتي **`Moyasar`** و**`Tap Payments`** (لدعم `مدى Mada`، `Apple Pay`، `STC Pay`، وعملة `SAR`)، مع اشتراط اجتياز اختبار البلد والعملة قبل التفعيل.

---

## 7. تصميم محرك الذكاء الاصطناعي وبوابة الاستدلال (`AI Inference Gateway & Engine`)

1. **فصل تام لبوابة الاستدلال (`services/inference_gateway`):**
   - خدمة خفيفة عالية التزامن تقف كجدار عازل أمام محركات النماذج، لا تملك أي عنوان IP عام، وتتواصل مع `FastAPI` حصراً عبر شبكة خاصة (`VPC / WireGuard`) مع **`mTLS 1.3`** وتوقيع **`HMAC-SHA256 + Timestamp + Nonce`**.
2. **المكونات الداخلية الثلاثة للبوابة:**
   - **`Model Router` (موجه النماذج):** يوجه الطلب إلى تجمع البطاقات المناسب حسب `model_slug`، ويراقب مقاييس الحمل الحي (`KV-Cache usage %` وعمق الطابور)، ويدعم التوجيه المدرك للكاش (`Prefix-Aware Routing`) لإرسال رسائل المحادثة الواحدة إلى نفس العقدة للاستفادة القصوى من `RadixAttention`.
   - **`Usage Meter` (عداد الاستهلاك الدقيق):** يحسب توكنات الإدخال والإخراج الفعلية من المُرمِّز الأصلي للنموذج (وليس تقديرات تقريبية بالحروف)، ويطبق معامل العدالة اللغوي إن وُجد، ويختم الإيصال الرقمي العائد لطبقة المحفظة.
   - **`Admission & Abort Controller` (متحكم القبول والإلغاء):** يفرض سقوف التوكنات الصارمة قبل إرسال الطلب للـ `GPU` (`Max Input = 4,096`, `Max Output = 1,024–2,048`)، ويرسل أمر `abort_request(stream_id)` للمحرك خلال `< 25ms` من قطع اتصال العميل لتحرير ذاكرة `VRAM` فوراً.
3. **المفاضلة المحسومة بين `SGLang` و`vLLM`:**
   - نعتمد **`SGLang`** كمحرك تشغيل افتراضي لنماذج عائلة `Qwen` لأن خوارزمية `RadixAttention` تعيد استخدام كاش البادئات تلقائياً عبر أدوار المحادثة المتتالية وتخفض `TTFT` بنسبة `20%–40%`.
   - نحتفظ بملف تشغيل **`vLLM v1`** جاهز خلف نفس البوابة المتوافقة مع OpenAI كخيار بديل فوري في حال إضافة نماذج ذات معماريات إقليمية خاصة (`Jais` / `ALLaM`) أو محولات `Multi-LoRA`.

---

## 8. تصميم إدارة النماذج الخاصة وتشكيلة النماذج المقترحة (`Owned Models Management & Selection`)

بما أن المالك طلب اقتراح التشكيلة الأنسب ومعايير الاختيار:

### 8.1 مصير النموذج الموجود حالياً في المستودع (`Repo Custom GPT`)
- النموذج الحالي (`Pre-LN GPT` بـ `4.87M / 25.6M` معامل + `ByteTokenizer`) **يُحافظ عليه بالكامل** داخل `Custom PyTorch Worker` تحت اسم `jebrex-nano-lab` لأغراض الأبحاث والتجارب الداخلية والمصنفات الخفيفة، لكن **لا يُستخدم كمحرك دردشة عام للمستخدمين** بسبب محدودية حجمه البارامتري وضريبة ترميز البايت (`12–45` كلمة عربية فقط في السياق).

### 8.2 معايير القبول الصارمة لأي نموذج تستضيفه المنصة
1. **ترخيص تجاري حر ونظيف (`Apache-2.0` أو ترخيص تجاري مملوك):** استبعاد التراخيص غير التجارية مثل `CC-BY-NC-4.0` (`Aya Expanse`) من الإطلاق التجاري.
2. **خصوبة مُرمِّز عادلة للعربية والفرنسية:** `vocab_size >= 128K` ومعدل تجزئة `< 1.55` توكن لكل كلمة عربية (مع تطبيق معامل عدالة تسعير `arabic_token_weight = 0.85` عند الحاجة حتى لا يدفع المستخدم العربي أكثر من نظيره الإنجليزي لنفس السؤال).
3. **دعم `Grouped-Query Attention (GQA)` وتكميم `FP8`:** لتقليص ذاكرة `KV-Cache` بنسبة `>= 75%` ومضاعفة عدد المستخدمين المتزامنين على كل بطاقة GPU.

### 8.3 تشكيلة نماذج الإطلاق المقترحة لـ JEBREX AI

| المعرّف في المنصة | النموذج الأساسي المقترح | الحجم والدقة | الترخيص | الاستخدام المستهدف | التسعير المقترح للمستخدم |
|---|---|---|---|---|---|
| **`jebrex-flash`** *(الافتراضي — 80% من الطلبات)* | `Qwen2.5-14B-Instruct` (أو `Qwen3-14B`) | `14B` بدقة **`FP8 (W8A8)`** | `Apache-2.0` | محادثات يومية سريعة وممتازة بالعربية والإنجليزية والفرنسية وتلخيص وكتابة | `1 Credit / 1K in`<br>`3 Credits / 1K out` |
| **`jebrex-pro`** *(العميق — 20% من الطلبات)* | `Qwen2.5-32B-Instruct` (أو `Qwen3-32B`) | `32B` بدقة **`AWQ-INT4`** (على 48GB) أو **`FP8`** (على 80GB) | `Apache-2.0` | الاستدلال المعقد، البرمجة المتقدمة، التحليل الطويل والرياضيات | `3 Credits / 1K in`<br>`9 Credits / 1K out` |
| **`jebrex-nano-lab`** *(مختبر داخلي)* | نموذج المستودع المخصص `JEBREX Custom GPT` | `25.6M` بدقة `BF16` | مملوك بالكامل للمشروع | تجارب التدريب المستمر للأوزان الخاصة بالمشروع | مجاني / تجريبي |

*(تتضمن إدارة النماذج التحقق الإلزامي من بصمة `SHA-256` لملفات الأوزان قبل التحميل، والتبديل الساخن `Blue/Green Model Swap` عبر تحديث جدول `ai_models` دون إيقاف المنصة).*

---

## 9. هيكل مجلدات المشروع (`Repository Directory Structure`)

يحافظ الهيكل على الحزم العلمية المُختبرة في الجذر (`tokenizer/`, `model/`, `training/`, `evaluation/`, `datasets/`) دون كسر مسارات الاستيراد لـ `271` اختباراً ناجحاً، ويبني المنصة الجديدة بنظافة تامة:

```text
jebrex-ai/
├── pyproject.toml                     # حزمة jebrex-ml-core الجذرية + إعدادات ruff / mypy / pytest / import-linter
├── docker-compose.yml                 # بيئة التطوير والتشغيل: postgres, redis, api, arq_worker, inference_gateway, web
├── tokenizer/                         # [محفوظ ✅] ByteTokenizer المُحقق منه
├── model/                             # [محفوظ ✅] معمارية GPT Pre-LN المُحققة منها
├── inference/                         # [محفوظ ✅] محرك التوليد المخصص للنواة المحلية
├── training/                          # [محفوظ ✅] محرك التدريب واستئناف نقاط الحفظ
├── evaluation/                        # [محفوظ ✅] أدوات التقييم متعدد اللغات
├── datasets/                          # [محفوظ ✅] محملات البيانات المسندة للقرص
│
├── apps/
│   ├── web/                           # Next.js 15 (App Router) + TypeScript Strict + Tailwind CSS
│   │   └── src/
│   │       ├── app/[locale]/          # (auth)/, (workspace)/chat/, (dashboard)/wallet/, usage/, settings/
│   │       ├── components/            # chat/, wallet/, ui/ (Radix WCAG 2.1 AA)
│   │       └── lib/                   # sse-client.ts, draft-vault.ts, api-client.ts
│   │
│   └── api/                           # Python 3.12 + FastAPI Modular Monolith
│       ├── alembic/                   # ترحيلات PostgreSQL 16 الإصدارية
│       └── src/jebrex_api/
│           ├── core/                  # config, db (asyncpg), redis (Lua scripts), security (Argon2id, CSRF), logging
│           ├── modules/
│           │   ├── auth/              # التسجيل، تفعيل البريد، الدخول، الجلسات المعتمة، الخروج
│           │   ├── users/             # الملف الشخصي، تصدير البيانات، حذف الحساب وتعمية القيود
│           │   ├── billing/           # المحفظة، الحجز الذري، التسوية، دفتر الأستاذ غير القابل للتعديل
│           │   ├── subscriptions/     # الخطط والمنح الدورية وسقوف التزامن
│           │   ├── models_catalog/    # سجل النماذج، التسعير، ومقاييس model_usage
│           │   ├── chat/              # المحادثات، الرسائل، منسق بث SSE، إعادة البث Last-Event-ID
│           │   └── audit/             # سجل التدقيق الأمني والمالي غير القابل للتعديل
│           └── workers/               # مهام Arq الخلفية (reaper.py, email_worker.py, grants_worker.py)
│
├── services/
│   ├── inference_gateway/             # بوابة الاستدلال الداخلية (mTLS + HMAC + Router + Meter + Queue)
│   └── custom_pytorch_worker/         # عامل معزول لتشغيل نماذج المستودع الخاصة (jebrex-ml-core)
│
├── packages/
│   └── api-contract/                  # مخطط OpenAPI 3.1 المصدّر وأنواع TypeScript المولدة آلياً
│
├── infra/
│   ├── nginx/                         # إعدادات TLS 1.3 و proxy_buffering off لـ SSE
│   ├── pgbouncer/                     # إعدادات تجمع المعاملات لمرحلة التوسع
│   └── observability/                 # لوحات Grafana وقواعد تنبيه Prometheus و OpenTelemetry
└── docs/
    └── architecture/                  # سجل المناظرة والتقرير الهندسي المعتمد
```

---

## 10. تصميم واجهات `API` وبروتوكول البث (`REST + SSE API Design`)

### 10.1 المسارات الرئيسية (`/api/v1`)
- **المصادقة والحسابات:**
  - `POST /api/v1/auth/register` — تسجيل حساب مستقل وإرسال رابط توثيق البريد.
  - `POST /api/v1/auth/verify-email` — توثيق البريد وصرف منحة الرصيد الترحيبية ذرياً لمرة واحدة.
  - `POST /api/v1/auth/login` — التحقق بـ `Argon2id` وإصدار كوكي `__Host-jebrex_sid` وتوكن `CSRF`.
  - `POST /api/v1/auth/logout` و`POST /api/v1/auth/logout-all` — إبطال فوري للجلسة أو كافة أجهزة المستخدم.
  - `GET /api/v1/users/me` | `GET /api/v1/users/me/export` | `DELETE /api/v1/users/me`.
- **المحفظة والرصيد والنماذج:**
  - `GET /api/v1/wallet` — الرصيد المتاح والمحجوز بالـ `Credits` و`micro_credits`.
  - `GET /api/v1/wallet/transactions?cursor=...&limit=20` — سجل المعاملات غير القابل للتعديل.
  - `POST /api/v1/wallet/topup` — شحن رصيد (محمي بـ `Idempotency-Key` وتوقيع Webhook بوابة الدفع).
  - `GET /api/v1/models` — قائمة النماذج النشطة وتسعيرة كل `1K` توكن وحالة الطابور الحية.
- **المحادثات والبث المتدفق (`SSE`):**
  - `POST /api/v1/conversations` | `GET /api/v1/conversations` | `PATCH /api/v1/conversations/{id}` | `DELETE /api/v1/conversations/{id}`.
  - `GET /api/v1/conversations/{id}/messages`.
  - `POST /api/v1/conversations/{id}/messages/stream` — يلزم بترويستي `Idempotency-Key` و`X-CSRF-Token` (ويدعم `Last-Event-ID` للاستئناف)؛ يبث الأحداث المعيارية: `reservation` $\rightarrow$ `queue_status` $\rightarrow$ `token` (`id: <seq>`) $\rightarrow$ `usage_settled` $\rightarrow$ `done` (أو `error`).
  - `POST /api/v1/streams/{stream_id}/cancel` — إلغاء فوري للبث وتحرير `KV-Cache` وتسوية التوكنات المولدة فقط.

### 10.2 هيكل الأخطاء القياسي الموحد (`RFC 9457 Error Envelope`)
تعود جميع الأخطاء ببنية JSON موحدة تضم `code` برمجياً ثابتاً، و`message` مترجماً، و`status`، و`request_id`، و`retry_after_ms`، مع رموز دقيقة: `401 AUTH_REQUIRED`, `402 INSUFFICIENT_CREDITS`, `403 CSRF_OR_ROLE_FORBIDDEN`, `409 IDEMPOTENCY_CONFLICT`, `413 PAYLOAD_TOO_LARGE`, `422 VALIDATION_FAILED`, `429 RATE_OR_CONCURRENCY_LIMIT`, `503 QUEUE_FULL_NO_CHARGE`.

---

## 11. خطة الحماية الشاملة (`Defense-in-Depth Security Plan`)

1. **أمن الرصيد المالي:** `micro_credits BIGINT`، حظر تعديل الرصيد من الواجهة، أقفال `SELECT ... FOR UPDATE` بترتيب خطي ثابت يمنع `Deadlock`، قيد `chk_wallet_conservation`، وزنادات تمنع `UPDATE/DELETE` على `credit_transactions` و`audit_logs`.
2. **أمن الحسابات والجلسات:** `Argon2id` مقيد بـ `Semaphore(4)`، مساواة زمن الاستجابة ضد كشف الحسابات، قفل تدريجي ذكي مع `Turnstile`، كوكيز `__Host-` مع `HttpOnly; Secure; SameSite=Lax`، وحماية `CSRF` ثلاثية (`Origin` + `X-CSRF-Token` HMAC + فرض `application/json`).
3. **أمن الواجهة والمخرجات (`Zero-XSS`):** حظر `dangerouslySetInnerHTML`، تعقيم `Markdown` عبر `rehype-sanitize`، عزل أي معاينة رسومية داخل `<iframe sandbox="">` منزوع الصلاحيات، وسياسة `Content-Security-Policy` بـ `nonce` ديناميكي تحظر `'unsafe-inline'` و`'unsafe-eval'`.
4. **أمن النماذج وبوابة الاستدلال:** انعدام الوصول العام لخوادم الـ `GPU`، مصادقة داخلية مزدوجة (`mTLS 1.3 + HMAC-SHA256 + Nonce Replay Guard`)، حظر حفظ أي مفتاح نموذج في المتصفح، تجريد الرموز الخاصة لقوالب المحادثة (`<|im_start|>`, `<|endoftext|>`) من مدخلات المستخدم لمنع تزوير الأدوار، وانعدام صلاحيات النظام (`Zero Ambient Authority` — لا وجود لأي تنفيذ أوامر أو `SSRF`).
5. **مكافحة الاستنزاف (`4-Tier Redis Lua Rate Limiting`):** تحديد معدل لكل `IP` على المصادقة، وسقف `2` بث متزامن لكل مستخدم، ودلو توكنات في الدقيقة لكل مستخدم، وصمام ضغط عكسي عالمي يرفض الطلبات الزائدة بـ `503` قبل حجز الرصيد (مع فصل سلة إعادة اتصال `Last-Event-ID` حتى لا يُعاقب مستخدمو شبكات الجوال).

---

## 12. خطة الأداء والتوسع وحسابات `10,000` زائر يومياً (`Performance, VRAM & Scaling Plan`)

### 12.1 الحساب الرياضي الدقيق لتحمل `10,000` زائر يومياً (`Little's Law`)
لا تعني `10,000` زيارة يومية وجود `10,000` طلب متزامن على بطاقة الـ `GPU`؛ بل تُشتق الأرقام هندسياً كالتالي:
- **الزوار اليوميون:** `10,000` زائر $\rightarrow$ نحو `2,000–3,000` مستخدم مسجل نشط يرسلون ما مجموعه `~60,000–80,000` رسالة يومياً (`~0.93 req/s` متوسط يومي، و`~3.7 req/s` في ساعات الذروة المسائية).
- **عند سقف الإطلاق المستهدف (`50` مستخدم دردشة نشط متزامن في اللحظة نفسها):**
  - يقضي المستخدم النشط في المتوسط `~6.75` ثوانٍ في استلام البث (`~320` توكن بسرعة `~50 tok/s`) و`~20` ثانية في قراءة الإجابة وكتابة السؤال التالي (`دورة التفاعل = 26.75 ثانية`).
  - بموجب **قانون ليتل ($B_{\text{avg}} = \lambda \times W_{\text{GPU}}$):**
    $$B_{\text{avg}} = 50 \times \frac{6.75}{26.75} = \mathbf{12.6 \approx 13\text{ تسلسلاً متزامناً داخل الـ GPU}}$$
  - وعند ذروة التكتل الإحصائي `p99`: **$B_{p99} = 22$ تسلسلاً متزامناً** بمعدل توليد كلي مطلوب يتراوح بين **`600` و`1,120` توكن/ثانية**.

### 12.2 مطابقة ذاكرة `VRAM` على البطاقة الرسومية
- نموذج **`Qwen2.5/3-14B-Instruct` بدقة `FP8`** على بطاقة **`NVIDIA L40S 48 GiB`**:
  - أوزان النموذج: `14.03 GiB` + سياق CUDA والتفعيلات: `3.47 GiB` = **`17.50 GiB` ثابتة**.
  - المتبقي الصافي لبركة `KV-Cache`: **`30.50 GiB`**!
  - مع `FP8 KV-Cache` (`0.375 GiB` لكل تسلسل كامل بطول `4,096` توكن): تتسع البطاقة الواحدة لـ **`81` تسلسلاً كاملاً في آنٍ واحد** (`3.7x` ضعف ذروة `50` مستخدماً متزامناً!) دون أي `Swap` أو `OOM`.

### 12.3 مسار التوسع السلس (`50` $\rightarrow$ `200` $\rightarrow$ `500` مستخدم متزامن) دون إعادة بناء

| المرحلة | المستخدمون المتزامنون | دفعة GPU اللحظية ($B_{\text{avg}} / B_{p99}$) | طبقة API وقاعدة البيانات | طبقة الـ GPU المستقلة |
|---|---|---|---|---|
| **الإطلاق (`Launch`)** | **حتى `50 CCU`** (`10K` زائر/يوم) | `13` متوسط / `22` ذروة | `1×` خادم تطبيقات (`4` عمال FastAPI + PG 16 + Redis 7) | **`1×` إلى `2× L40S 48GB`** (`14B FP8` + `32B AWQ`) |
| **النمو (`Growth`)** | **حتى `200 CCU`** (`40K` زائر/يوم) | `51` متوسط / `68` ذروة | `2×` نسخ FastAPI + تفعيل **`PgBouncer`** (`Transaction Mode`) | **`4× L40S 48GB`** (أو **`2× H100 80GB`**) خلف نفس `Gateway` |
| **الذروة (`Scale`)** | **حتى `500 CCU`** (`100K+` زائر/يوم) | `127` متوسط / `153` ذروة | `4×` نسخ FastAPI + نسخة قرائية `PG Read Replica` + عنقود `Redis` | **`8× L40S 48GB`** (أو **`4× H100 80GB`**) مع توجيه مدرك للكاش |

---

## 13. خطة الاختبارات ومعايير القبول (`QA & Verification Plan`)

تُنفذ الاختبارات آلياً في `CI/CD` ضد `PostgreSQL 16` و`Redis 7` حقيقيين (يُمنع استخدام المحاكاة الصورية في اختبارات المحفظة والتزامن):

1. **اختبار السباق المالي الحاسم (`50-Parallel Single-Balance Race`):** حساب برصيد يكفي طلباً واحداً + `50` طلباً متوازياً في نفس اللحظة $\rightarrow$ نجاح **`1` فقط (`200`)** وفشل **`49` برمز `402`**، ورصيد المحفظة مطابق لمجموع قيود الدفتر بنسبة `100%`.
2. **اختبار عدم التكرار (`Idempotency Replay`):** إرسال `10` طلبات متزامنة بنفس `Idempotency-Key` $\rightarrow$ حجز واحد وخصم واحد فقط.
3. **اختبارات قطع واستئناف `SSE` (`Toxiproxy`):** قطع الشبكة عند التوكن `150/400` لمدة `3` ثوانٍ $\rightarrow$ استئناف بـ `Last-Event-ID: 150` بصفر توكنات مفقودة أو مكررة؛ واختبار خطأ `5xx` داخلي $\rightarrow$ استرداد `100%` من الحجز؛ واختبار زر `Stop` $\rightarrow$ تحرير `KV-Cache` خلال `< 200ms`.
4. **اختبارات الأمان والواجهة (`Playwright + axe-core`):** حقن `<svg onload=...>` عبر البث (`0` تنفيذ `XSS`، `0` أخطاء `ReferenceError`)، بقاء المسودة محفوظة عند `402`، وصفر مخالفات حرجة في `WCAG 2.1 AA` عبر `ar/en/fr`.
5. **أهداف اختبارات الحمل الرقمية (`k6 SSE Load Matrix`):**
   - عند **`50 CCU`:** `API p95 <= 120ms` | `Queue Wait p95 <= 250ms` | `TTFT p95 <= 800ms` | سرعة بث `>= 25 tok/s` | أخطاء `< 0.10%` | `0 CUDA OOM`.
   - عند **`200 CCU`:** `API p95 <= 200ms` | `TTFT p95 <= 2,200ms` | سرعة بث `>= 18 tok/s` | أخطاء `< 0.25%`.
   - عند **`500 CCU`:** `API p95 <= 350ms` | `TTFT p95 <= 5,000ms` | سرعة بث `>= 12 tok/s` | أخطاء `< 0.50%`.
6. **مناورة استعادة الكوارث (`PITR Drill`):** تنفيذ حذف تدميري متعمد في بيئة الاختبار واستعادة قاعدة البيانات لنقطة `T - 1s` خلال `< 30` دقيقة بتطابق مالي `100%`.

---

## 14. خطة الاستضافة والمقارنة الهندسية والمالية (`Hosting Strategy: Cloud vs Bare-Metal vs Hybrid`)

بما أن المالك طلب مقارنة هندسية ومالية لحسم مكان تشغيل النماذج:

| معيار المقارنة | **الخيار أ: سحابة GPU مخصصة مستأجرة**<br>*(RunPod Secure / Lambda / Nebius)* | **الخيار ب: امتلاك خوادم GPU خاصة**<br>*(شراء واستضافة في مركز بيانات Tier-3)* | **الخيار ج: الهجين المرحلي (الموصى به)**<br>*(سحابة أول 6 أشهر $\rightarrow$ قاعدة مملوكة + ذروة سحابية)* |
|---|---|---|---|
| **رأس المال التأسيسي (`CapEx` اليوم 1)** | **`$0`** | **`$25,000 – $32,000`** (خادم `2× L40S`) | **`$0` عند الإطلاق** (شراء مدروس بعد ثبات الإشغال) |
| **التكلفة الشهرية عند `50 CCU`** | **`$800/شهر`** (`1× L40S`) أو **`$1,600/شهر`** (`2× L40S HA`) | **`$450 – $700 / شهر`** (استضافة وكهرباء وشبكة) | **`$800–$1,600/شهر`** (أول 6 أشهر) ثم **`~$900/شهر`** |
| **إجمالي التكلفة لـ 3 سنوات (`3Y TCO`)** | `~$58,000 – $75,000` (`2× L40S`) | `~$41,000 – $55,000` *(بشرط عدم تعطل البطاقات خارج الضمان)* | **`~$50,000 – $61,000`** |
| **نقطة التعادل المالي للامتلاك** | خط الأساس | **`15 – 19 شهراً`** عند إشغال مستمر `> 65%` | يبدأ الوفر الصافي من الشهر 14 بلا مخاطرة مسبقة |
| **مخاطر التوقف (`Hardware SPOF`)** | **منخفضة جداً** (استبدال برمجي خلال دقائق) | **عالية** عند امتلاك خادم وحيد (تعطل اللوحة/الذاكرة يوقف المنصة أياماً) | **الأكثر أماناً** (تحويل تلقائي للسحابة في `< 2s` عند صيانة الخادم المملوك) |

> [!TIP]
> **الحكم المالي والهندسي للاستضافة:** ابدأ في **الأشهر 1–6 باستئجار بطاقات `GPU` سحابية مخصصة (`Dedicated Cloud GPU`)** في مركز بيانات أوروبي/قريب جغرافياً من المستخدمين (`< 45ms` زمن شبكة) دون إنفاق دولار واحد في شراء عتاد قبل قياس سلوك الـ `10,000` زائر الفعلي؛ وبمجرد تجاوز الإشغال المستمر `65%` بعد الشهر السادس، انقل الحمل القاعدي إلى خادم مملوك في مركز بيانات مع إبقاء السحابة لتغطية الذروة والتعافي الفوري.

---

## 15. التكاليف التشغيلية المتوقعة وتكلفة المحادثة الواحدة (`Unit Economics & Expected Costs`)

*(محسوبة بأسعار عام 2026 شاملة خوادم التطبيقات و`PostgreSQL` و`Redis` والنسخ الاحتياطي وبطاقات `L40S 48GB` المخصصة)*:

| شريحة التشغيل | تكوين البنية التحتية | التكلفة الشهرية الكلية المتوقعة | السعة الشهرية للرسائل | **التكلفة الفعلية لكل `1,000` رسالة دردشة** *(متوسط `1.5K` إدخال + `320` إخراج)* |
|---|---|---|---|---|
| **1. إطلاق اقتصادي رشيق (`Lean Launch — 50 CCU`)** | `1× L40S 48GB` (`Qwen-14B FP8`) + خادم تطبيقات وDB مخصص + نسخ احتياطي | **`$920 – $1,150 / شهر`** | حتى `1,800,000` رسالة/شهر (`60K`/يوم) | **`~$0.55 – $0.68` لكل `1,000` رسالة**<br>(`$0.0006` للرسالة الواحدة!) |
| **2. إطلاق عالي التوافر بنموذجين (`HA Dual-Model — 50–100 CCU`)** | `2× L40S 48GB` (`14B FP8` + `32B AWQ` مع تكرار HA) + خوادم Web/API/DB محمية | **`$1,750 – $2,250 / شهر`** | حتى `2,400,000` رسالة/شهر (`80K`/يوم) | **`~$0.75 – $0.95` لكل `1,000` رسالة**<br>(`~$0.009` للمحادثة الكاملة من 10 رسائل!) |
| **3. ضغط متوسط (`Growth — 200 CCU`)** | `4× L40S 48GB` (أو `2× H100 80GB`) + عنقود PG HA + PgBouncer + Redis | **`$3,400 – $4,600 / شهر`** | حتى `7,500,000` رسالة/شهر | **`~$0.50 – $0.62` لكل `1,000` رسالة** |
| **4. ضغط مرتفع (`Peak Scale — 500 CCU`)** | `8× L40S` (أو `4× H100`) بنمط هجين + عنقود API متعدد العقد | **`$6,800 – $9,500 / شهر`** | حتى `18,000,000+` رسالة/شهر | **`~$0.42 – $0.53` لكل `1,000` رسالة** |

---

## 16. مراحل تنفيذ المشروع (`Phased Implementation Roadmap`)

يُنفذ البناء عبر **7 مراحل متسلسلة محكومة ببوابات اختبار آلية** (بعد موافقة المالك على هذا التقرير):

1. **المرحلة 1 — تأسيس الهيكل وقاعدة البيانات (`Foundation & PostgreSQL Schema`):** تهيئة هيكل المجلدات (`apps/web`, `apps/api`, `services/inference_gateway`, `docker-compose.yml`)، بناء نماذج `SQLAlchemy 2.0` وهجرة `Alembic` للجداول الـ 11 مع قيود `chk_wallet_conservation` وزنادات عدم التعديل، واجتياز اختبارات القيود.
2. **المرحلة 2 — نظام الحسابات والجلسات والحماية (`Auth, Sessions & Security`):** تنفيذ التسجيل، توثيق البريد، تجزئة `Argon2id` مع `Semaphore(4)`، جلسات `__Host-jebrex_sid` في `PostgreSQL + Redis`، وحماية `CSRF` و`Rate Limiting`.
3. **المرحلة 3 — محرك المحفظة والأرصدة الذري (`Credits Wallet & Reaper`):** تنفيذ خدمة الحجز والتسوية والاسترداد بـ `micro_credits` ومفاتيح `Idempotency-Key` وعامل `Arq Reaper`، واجتياز اختبار الـ `50` طلباً متوازياً على رصيد وحيد.
4. **المرحلة 4 — بوابة الاستدلال وتشغيل النماذج (`AI Inference Gateway & Models`):** بناء `services/inference_gateway` بعقد OpenAI الداخلي وتوقيع `mTLS/HMAC`، وربط حاوية `SGLang / vLLM` وعامل `Custom PyTorch Worker` مع عداد التوكنات وسقوف الحماية وإلغاء الـ `GPU` الفوري.
5. **المرحلة 5 — محرك المحادثات وبث `SSE` (`Conversations & Resilient SSE`):** ربط دورة الحجز بالبث المتدفق الحقيقي، ومخزن `90s` في `Redis` لدعم `Last-Event-ID`، وعقد التسوية ثلاثي الحالات (`3-Way Settlement`).
6. **المرحلة 6 — الواجهة الأمامية وتجربة المستخدم (`Next.js UI & Transparent Credits UX`):** بناء واجهة المحادثة بثلاث لغات (`RTL/LTR`)، العرض الآمن لـ `Markdown`، كبسولة الرصيد الحية وإيصالات الرسائل، خزنة المسودات `draft-vault.ts`، ولوحة المحفظة والإعدادات مع فحص `WCAG 2.1 AA`.
7. **المرحلة 7 — المراقبة، التعافي من الكوارث، واختبارات الحمل (`Observability, PITR & Load Certification`):** ربط `OpenTelemetry + Prometheus + Grafana`، إعداد وتجربة `pgBackRest PITR`، وتشغيل اختبارات الحمل الحية (`50 / 200 / 500 CCU`) لإصدار شهادة الجاهزية للإنتاج.

---

## 17. سجل المخاطر والحلول الهندسية (`Risks & Mitigations`)

| المخاطرة | الأثر | الحل الهندسي المدمج في التصميم |
|---|---|---|
| **استنزاف الـ `GPU` عبر بوتات تنشئ حسابات مجانية** | حرق ميزانية الحوسبة وإبطاء المستخدمين الحقيقيين | صفر رصيد ترحيبي قبل توثيق البريد + حظر نطاقات البريد المؤقت + `Turnstile` + محدد معدل `Redis` لكل `IP`. |
| **استنزاف تجمّع اتصالات `PostgreSQL` أثناء البث الطويل** | سقوط الموقع بالكامل عند `25–30` مستخدماً فقط | حظر فتح جلسة DB أثناء البث؛ معاملتان قصيرتان منفصلتان (`Tx1 < 3ms` للحجز و`Tx2 < 3ms` للتسوية) + `PgBouncer`. |
| **تجميد أرصدة المستخدمين عند انهيار حاوية `FastAPI`** | خسارة أرصدة المستخدمين وفقدان الثقة المالية | حقل `expires_at` على كل حجز + عامل `Reaper` كل `30` ثانية يحسم أو يعيد الرصيد تلقائياً. |
| **عدم عدالة استهلاك التوكنات للنصوص العربية** | دفع المستخدم العربي ضعف تكلفة المستخدم الإنجليزي | اختيار نماذج بمفردات `152K` (`Qwen2.5/3`) + معامل وزن لغوي `arabic_token_weight` قابل للضبط في جدول `ai_models`. |
| **تعطل بطاقة الـ `GPU` المفاجئ** | توقف خدمة المحادثة | عزل البوابة خلف `Model Router` يدعم عقدتين (`2× L40S`) أو تحويل الطوارئ الفوري مع تحرير `100%` من الحجز عند أي خطأ `5xx`. |

---

## 18. قائمة القرارات النهائية والافتراضات غير المحسومة (`Final Decisions & Open Assumptions`)

### أ. الخلاصة الحاكمة للخلافات المحسومة
1. **المعمارية:** `Python 3.12 + FastAPI Modular Monolith` + `Next.js 15` + `PostgreSQL 16` + `Redis 7` + `AI Inference Gateway` منفصلة (تفوق حاسم على `Microservices` وعلى `Node.js` لهذا المستودع).
2. **الجلسات:** كوكيز مرجعية معتمة `__Host-jebrex_sid` محمية بـ `SHA-256` في الخادم (إبطال في `0ms` وصفر سباقات تدوير أثناء البث).
3. **المحاسبة والرصيد:** `micro_credits BIGINT` + معادلة حفظ الطاقة في `PostgreSQL` + تسوية ثلاثية تحمي المنصة من سرقة الاستدلال وتحمي المستخدم من دفع ثمن أخطاء الخادم `5xx`.
4. **النماذج والعتاد المقترح للإطلاق:** `Qwen2.5/3-14B FP8` (+ `32B AWQ` للاستدلال العميق) بترخيص `Apache-2.0` عبر `SGLang` على بطاقات `L40S 48GB` مستأجرة سحابياً لأول `6` أشهر قبل الانتقال للنموذج الهجين.

### ب. القرارات التشغيلية المعتمدة من المالك (`Approved Operational Policies`)
1. **بيئة التطوير والاختبار المحلية (`Docker Desktop`):** تشغيل `PostgreSQL 16` و`Redis 7` وبيئة اختبارات التزامن واستعادة النسخ الاحتياطية محلياً عبر `Docker Compose`، مع **فصل صارم وتام بين بيانات التطوير وبيانات الإنتاج** وحظر وضع أي بيانات حقيقية للعملاء في البيئة المحلية (الاعتماد حصراً على بيانات اصطناعية مولّدة `Synthetic Seed Data`).
2. **نظام الشحن والمنحة الترحيبية:** نظام `Credits` داخلي بـ `BIGINT micro_credits` مستقل عن بوابات الدفع، مع قسائم شحن قابلة للإدارة والإلغاء بصلاحيات محددة، ومنحة ترحيبية تعادل `~30` رسالة بعد توثيق البريد محمية ضد التكرار، وتقييم `Moyasar` و`Tap` أولاً للسوق السعودي بعد التحقق من دعم البلد والعملة.
3. **مرونة شريحة الـ `GPU` عند الإطلاق:** يدعم `AI Inference Gateway` تشغيل بطاقة `1× L40S 48GB` رشيقة أو `2× L40S 48GB` عالية التوافر عبر الإعدادات فقط دون أي تعديل على قاعدة البيانات أو كود المنصة.

