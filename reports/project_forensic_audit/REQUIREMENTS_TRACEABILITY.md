# مصفوفة تتبع المتطلبات والتحقق من مواصفات v1.3 (`REQUIREMENTS_TRACEABILITY.md`)

يوثق هذا التقرير:
1. التحقق التفصيلي من جميع النقاط الـ **20** الخاصة بمواصفات **JEBREX AI v1.3** (`المرحلة الخامسة — القسم 7`).
2. مصفوفة تتبع المتطلبات الشاملة (`88` متطلباً عبر المجالات الـ 11 — `المرحلة الثانية — القسم 4`).

---

## 1. التحقق الخاص من النقاط الـ 20 لمواصفات `JEBREX AI v1.3`

| # | نقطة مواصفات v1.3 | موجودة؟ | تنفيذها صحيح؟ | يوجد اختبار؟ | اجتازت الاختبار؟ | النواقص والمطلوب لإغلاقها |
|---:|---|:---:|:---:|:---:|:---:|---|
| 1 | **Refresh Token Grace Period** | لا | لا | لا | لا | غياب كامل لـ Refresh Tokens؛ يجب بناء تدوير التوكنات مع فترة سماح (`مثلاً 10–30 ثانية`) للطلبات المتزامنة من تبويبات متعددة |
| 2 | **جدول `token_rotations`** | لا | لا | لا | لا | إنشاء جدول `token_rotations` في `PostgreSQL` لتتبع سجل التدوير (`family_id`, `parent_jti`, `replaced_by_jti`, `grace_expires_at`, `revoked_at`) |
| 3 | **OAuth Transaction Cookies** | لا | لا | لا | لا | بناء تدفق Google OAuth 2.0 مع كوكيز معاملات مشفرة/موقعة قصيرة العمر (`HttpOnly`, `Secure`, `SameSite=Lax`) لحفظ `state` و`nonce` و`code_verifier` |
| 4 | **Quota `used` / `reserved`** | لا | لا | لا | لا | إنشاء `quota_periods` بحقلي `used` و`reserved` مع قيد `CHECK (used >= 0 AND reserved >= 0 AND used + reserved <= quota_limit)` |
| 5 | **Quota Expiration Atomicity** | لا | لا | لا | لا | بناء عامل خلفية (`BullMQ`) ينفذ معاملة ذرية (`SELECT ... FOR UPDATE SKIP LOCKED`) لتحويل الحجوزات المنتهية إلى `EXPIRED` وإنقاص `reserved` وتسجيل قيد عكسي في `quota_ledger` |
| 6 | **Quota Confirm تجاوز الحجز (`Actual > Reserved`)** | لا | لا | لا | لا | معالجة الحالة التي يتجاوز فيها الاستهلاك الفعلي للتوكنات القيمة المحجوزة مسبقاً دون خرق القيد (أو السماح بتسوية عجز مسجل وفق قاعدة v1.3 الصريحة مع منع الحجوزات الجديدة حتى التسوية) |
| 7 | **Daily + Monthly Reservations** | لا | لا | لا | لا | حجز ذري متزامن في فترتي الحصة اليومية والشهرية بترتيب أقفال ثابت (`ORDER BY period_type, period_start FOR UPDATE`) لمنع الجمود (`Deadlock`) |
| 8 | **SSE Event Sequence** | لا | لا | لا | لا | استبدال JSON المجمّع ببث `text/event-stream` حقيقي مع تخصيص أرقام تسلسلية رتيبة (`seq: 1, 2, ...`) وحفظها في جدول `stream_events` |
| 9 | **Replay / Resume / Re-execute** | لا | لا | لا | لا | دعم ترويسة `Last-Event-ID` لإعادة بث الأحداث المحفوظة (`Replay`)، واللحاق بالبث النشط (`Resume`)، أو إعادة التنفيذ الآمن عند الفشل قبل أول توكن (`Re-execute`) مع منع التكرار |
| 10 | **HMAC + Nonce + Replay Protection** | لا | لا | لا | لا | تأمين جميع الطلبات بين `Next.js BFF` و`Express API` (وخدمة الاستدلال المحلية) بترويسات `X-Signature-HMAC`, `X-Timestamp`, `X-Nonce` مع تخزين `nonce` في `Redis` بمهلة صلاحية (`SET NX EX`) |
| 11 | **mTLS** | لا | لا | لا | لا | يوجد `TLS 1.3` أحادي الجانب فقط؛ يجب إعداد سلطة شهادات داخلية (`Internal CA`) وتفعيل `requestCert: true, rejectUnauthorized: true` بين الخدمات |
| 12 | **Provider Abort Contract** | جزئياً ومعيب | لا | جزئياً (محلي فقط) | جزئياً | في `InferenceEngine` إشارة الإيقاف عالمية مشتركة (`FND-011`) وفي المزودين الخارجيين غائبة؛ يجب تمرير `AbortSignal` مستقل لكل `stream_id` وإلغاء اتصال المزود فوراً عند انقطاع العميل |
| 13 | **Cost Reporting** | لا | لا | لا | لا | بناء جدول أسعار لكل نموذج (`input_cost_per_1m`, `output_cost_per_1m`) وتسجيل التكلفة الفعلية بالدولار/الميكرو-سنت مع عدد التوكنات لكل طلب |
| 14 | **Outbox + BullMQ** | لا | لا | لا | لا | إنشاء جدول `outbox_events` ضمن نفس معاملة قاعدة البيانات + مرحّل (`Outbox Relay`) يدفع المهام إلى طوابير `BullMQ` على `Redis` |
| 15 | **PostgreSQL HA** | لا | لا | لا | لا | استبدال `SQLite` بـ `PostgreSQL` مع عقدة أساسية ونسخة متماثلة (`Primary + Standby / Patroni`) وتجمّع اتصالات (`PgBouncer` / `pg.Pool`) |
| 16 | **Backup + PITR** | جزئياً (`SQLite` فقط) | جزئياً | نعم (`SQLite`) | نعم | النسخ الحالي خاص بـ `SQLite` فقط وبدون PITR؛ يجب تفعيل أرشفة `WAL` المستمرة لـ `PostgreSQL` (`pgBackRest` / `WAL-G`) واختبار الاستعادة لنقطة زمنية |
| 17 | **User Export + Deletion** | جزئياً (حذف ناقص فقط) | لا | جزئياً | جزئياً (يغفل RAG والتوكن) | إضافة مسار تصدير كامل `GET /api/v1/users/me/export`، وإصلاح الحذف ليشمل جميع الجداول (`RAG`, الجلسات، الذكريات، إبطال التوكنات فوراً، وتسجيل حدث تطهير عبر `Outbox`) |
| 18 | **Security Monitoring** | جزئياً جداً | لا | لا | لا | إضافة جدول `security_incidents` ومقاييس `Prometheus` وقواعد تنبيه `AlertManager` (تجاوز الحصص، كشف إعادة استخدام Refresh Token، هجمات القوة الغاشمة، فشل HMAC) + ربط `Sentry` |
| 19 | **Load Testing** | جزئياً (`16` طلباً فقط) | لا | جزئياً | نعم (نطاق ضيق جداً) | كتابة وتشغيل سيناريوهات `k6` فعلية لـ 10,000 زائر يومياً، و5,000 اتصال متزامن، واختبار الذروة المفاجئة، وتوثيق `p50/p95/p99` ومعدل الخطأ |
| 20 | **مراحل التنفيذ `0` إلى `8`** | غير منفذة لـ `JEBREX v1.3` | لا | لا | لا | المراحل الموجودة في المستودع (`Phases 3–24` و`Stages A–L`) تخص النموذج التجريبي `NourAI`؛ يجب تنفيذ خارطة المراحل `0` إلى `8` المفصلة في `REMAINING_WORK_PLAN.md` |

---

## 2. جدول تتبع المتطلبات الشامل (`88` متطلباً عبر المجالات الـ 11)

| الميزة / المتطلب | المطلوب | الموجود فعلياً | الدليل | الحالة |
|---|---|---|---|---|
| **ARCH-01** فصل الواجهة الأمامية والخلفية | حدود صارمة عبر API فقط | الواجهة تستدعي المزودين مباشرة وتكرر منطق الخادم | `ui/index.html:2029-2592` | `PARTIALLY_IMPLEMENTED` |
| **ARCH-02** طبقة BFF | Next.js BFF يدير الجلسات والكوكيز | لا يوجد BFF؛ استضافة ثابتة على Firebase | `firebase.json:1-59` | `NOT_IMPLEMENTED` |
| **ARCH-03** مسؤوليات الخدمات واتجاه الاعتماديات | خدمات معيارية بلا اعتماديات دائرية | ML معياري ونظيف، لكن `api/backend.py` متضخم و`nourai/engines.py` ميت | `api/backend.py:1-1050`, `nourai/engines.py` | `PARTIALLY_IMPLEMENTED` |
| **ARCH-04** إدارة الإعدادات | إعدادات مركزية محققة الصلاحية | `ProjectConfig` للتدريب فقط؛ إعدادات الخادم مبعثرة | `configs/configuration.py:10-119` | `PARTIALLY_IMPLEMENTED` |
| **ARCH-05** معالجة الأخطاء الموحدة | غلاف أخطاء موحد بلا تسريب أو انهيار | انهيار عند JSON تالف أو معاملات غير رقمية | `deployment/production.py:251-253` | `PARTIALLY_IMPLEMENTED` |
| **ARCH-06** قابلية التوسع الأفقي | خوادم عديمة الحالة (`Stateless`) | قواميس جلسات ومستخدمين ومحدد معدل داخل ذاكرة العملية | `api/backend.py:36,196,218` | `CONFLICTING_DESIGN` |
| **ARCH-07** إزالة نقاط الفشل المفردة | تكرار التطبيق وقاعدة البيانات والطوابير | عملية وحيدة + ملف `SQLite` وحيد | `run_nourai.py:115-130` | `NOT_IMPLEMENTED` |
| **ARCH-08** حوكمة المستودع والفروع | مصدر حقيقة موحد ومواصفات موثقة | 3 فروع متضاربة الهوية وغياب مواصفات `JEBREX v1.3` | `.git` (`main`, `dev/v3.7`, `comprehensive_project_audit`) | `CONFLICTING_DESIGN` |
| **FE-01** إطار Next.js + TS + Tailwind + shadcn | مكدس React/Next.js حديث ومنمّط | ملف HTML/JS تقليدي وحيد (`3,074` سطراً) | `ui/index.html:1-3074` | `CONFLICTING_DESIGN` |
| **FE-02** واجهة المصادقة والحساب | تسجيل دخول Google، ملف شخصي، خروج، حذف | لا توجد أي واجهة مصادقة؛ تسجيل ضيف صامت فقط | `ui/index.html:1286-1316` | `NOT_IMPLEMENTED` |
| **FE-03** واجهة المحادثة متعددة اللغات والتجاوب | دعم AR RTL / EN / FR وهاتف/سطح مكتب | منفذة وتعمل مع إدارة الجلسات والوضع الليلي | `ui/index.html:731-804, 1070-1104`, `test_phase19` | `IMPLEMENTED_AND_VERIFIED` |
| **FE-04** واجهة البث التدريجي الحقيقي | `fetch` + `ReadableStream` SSE | انتظار `response.json()` ثم تأخير شكلي `12ms` | `ui/index.html:2666-2687` | `CONFLICTING_DESIGN` |
| **FE-05** مسار الذكاء الاصطناعي في المتصفح | عمل خالٍ من استثناءات وقت التشغيل | ينهار بـ `ReferenceError: cleanAnswerFormat is not defined` | `ui/index.html:2002` | `BROKEN` |
| **FE-06** حالات الخطأ والتحميل والتحقق من النماذج | عرض أخطاء شامل وحدود مدخلات وقائمة ملفات | `#rag-docs-list` ميت، ابتلاع استثناءات، غياب `maxlength` | `ui/index.html:1047, 2070, 2882` | `PARTIALLY_IMPLEMENTED` |
| **FE-07** إمكانية الوصول (`Accessibility`) | توافق WCAG للوحات المفاتيح والنوافذ | تسميات أساسية موجودة؛ غياب حجز التركيز و`role="dialog"` | `ui/index.html:973, 1053` | `PARTIALLY_IMPLEMENTED` |
| **FE-08** حماية الواجهة من XSS وترويسات الأمان | تعقيم كامل + CSP صارم بدون `unsafe-inline` | ثغرة XSS عبر `<svg>` في السطر `1757` وغياب CSP في Firebase | `ui/index.html:1757`, `firebase.json:12` | `BROKEN` |
| **BE-01** إطار الخادم Node.js + Express + TS | خادم Express مهيكل بـ TypeScript | `ThreadingHTTPServer` في بايثون | `deployment/production.py:294` | `CONFLICTING_DESIGN` |
| **BE-02** إصدارات API وتوثيق OpenAPI | `/api/v1/*` مع مخطط OpenAPI مطابق 100% | `/api/v1/*` موجود؛ `openapi.json` يغفل 6 مسارات وكل المخططات | `api/backend.py:389-436` | `PARTIALLY_IMPLEMENTED` |
| **BE-03** وسائط HTTP وحدود حجم الطلب وتمرير IP | فحص حجم الطلب ومعالجة JSON وتمرير IP العميل | حجم طلب غير محدود، انهيار JSON، وعدم تمرير `client_ip` | `deployment/production.py:250-261` | `BROKEN` |
| **BE-04** التحقق المهيكل من المدخلات | مخططات تحقق شاملة لكل الحقول | فحص يدوي جزئي؛ تحويلات `float`/`int` غير محمية | `api/backend.py:759-801` | `PARTIALLY_IMPLEMENTED` |
| **BE-05** التفويض وصلاحيات الأدوار (`RBAC`) | منع تصعيد الصلاحيات وحماية مسارات الإدارة | أي مجهول يسجل نفسه `role="admin"` عبر `/users/register`! | `api/backend.py:588-595` (`PoC 1`) | `BROKEN` |
| **BE-06** تحديد المعدل (`Rate Limiting`) | حماية شاملة موزعة لكل المسارات الحساسة | يغفل `/register` و`/auth/token` ويتشارك `127.0.0.1` في الخادم الحي | `api/backend.py:588-632` (`PoC 4`) | `PARTIALLY_IMPLEMENTED` |
| **BE-07** التسجيل المنظم وتتبع الطلبات | سجلات JSON منقحة + `X-Request-ID` | السجلات معطلة (`return`) ولا يوجد `request_id` | `deployment/production.py:246-247` | `NOT_IMPLEMENTED` |
| **BE-08** مفاتيح عدم التكرار (`Idempotency`) | دعم `Idempotency-Key` للعمليات الإنشاءية | غير موجود | `api/backend.py` | `NOT_IMPLEMENTED` |
| **BE-09** معاملات قاعدة البيانات الذرية | معاملات ذرية موحدة عبر العمليات المركبة | اتصالات منفصلة غير ذرية في حذف الحساب | `api/backend.py:633-641` | `PARTIALLY_IMPLEMENTED` |
| **AUTH-01** Google OAuth 2.0 + PKCE | تدفق رمز التفويض مع PKCE | غير موجود | `api/backend.py` | `NOT_IMPLEMENTED` |
| **AUTH-02** كوكيز معاملات OAuth والتحقق من ID Token | `state` + `nonce` + فحص توقيع Google JWKS | غير موجود | `api/backend.py` | `NOT_IMPLEMENTED` |
| **AUTH-03** توكنات JWT RS256 | توقيع غير متماثل RS256 قياسي | توكن مخصص متماثل `HMAC-SHA256` | `api/backend.py:156-186` | `CONFLICTING_DESIGN` |
| **AUTH-04** Access + Refresh Tokens | توكن وصول قصير + توكن تحديث مدار | توكن وصول واحد فقط (`3600s`) | `api/backend.py:152` | `PARTIALLY_IMPLEMENTED` |
| **AUTH-05** تدوير التوكنات وجدول `token_rotations` | تدوير إلزامي مسجل في قاعدة البيانات | غير موجود | — | `NOT_IMPLEMENTED` |
| **AUTH-06** فترة سماح التدوير (`Grace Period`) | تحمل الطلبات المتزامنة أثناء التدوير | غير موجود | — | `NOT_IMPLEMENTED` |
| **AUTH-07** كشف إعادة الاستخدام وعائلات الجلسات | إبطال العائلة بالكامل عند سرقة توكن قديم | غير موجود | — | `NOT_IMPLEMENTED` |
| **AUTH-08** إبطال الجلسات وتسجيل الخروج | إبطال فوري للتوكنات عند الخروج أو حذف الحساب | توكن المستخدم المحذوف يظل صالحاً ويعمل! | `api/backend.py:168-186, 633` (`PoC 2`) | `BROKEN` |
| **AUTH-09** تجزئة كلمات المرور الآمنة | خوارزمية قوية مع ملح ومقارنة زمن ثابت | `PBKDF2-HMAC-SHA256` (`100k` تكرار) + `compare_digest` | `api/backend.py:91-124`, `test_phase20` | `IMPLEMENTED_AND_VERIFIED` |
| **AUTH-10** أمان الكوكيز وحماية CSRF | `HttpOnly`, `Secure`, `SameSite`, + CSRF Token | غياب `HttpOnly` و`Secure` وغياب حماية CSRF | `api/backend.py:607, 619` | `BROKEN` |
| **AI-01** المُرمِّز ومعمارية المحول المحلي | ByteTokenizer + Pre-LN GPT سليم رياضياً | منفذ ومختبر عبر 3 أحجام؛ النموذج المدرب يحفظ 6 جمل فقط | `tokenizer/byte_tokenizer.py`, `model/transformer.py` | `IMPLEMENTED_AND_VERIFIED` |
| **AI-02** محرك الاستدلال المحلي والقياس | استراتيجيات معاينة + سلاسل توقف + TTFT/tok/s | منفذ ومختبر في `InferenceEngine` | `inference/engine.py:62-292`, `test_phase17` | `IMPLEMENTED_AND_VERIFIED` |
| **AI-03** تجريد المزودين وعقود المحولات | واجهة موحدة ومحولات مستقلة لكل مزود | استدعاءات `urlopen`/`fetch` مباشرة مكررة | `nourai/web_search.py:654-734` | `NOT_IMPLEMENTED` |
| **AI-04** عقد إلغاء الطلب (`AbortSignal`) | إلغاء معزول لكل طلب يمتد إلى المزود | `_stop_event` عالمي يوقف طلبات المستخدمين الآخرين! | `inference/engine.py:122`, `api/backend.py:750` | `BROKEN` |
| **AI-05** المهل وإعادة المحاولة وتصنيف الأخطاء | مهل + تراجع أسي + تصنيف أخطاء المزود | مهل ثابتة فقط مع ابتلاع كافة الاستثناءات | `nourai/web_search.py:699-733` | `PARTIALLY_IMPLEMENTED` |
| **AI-06** التحول التلقائي بين المزودين (`Failover`) | تحول محكوم بقاطع دائرة ومزودين معتمدين | تحول بدائي يرسل البيانات لـ Pollinations غير الموثق | `nourai/web_search.py:683-733` | `PARTIALLY_IMPLEMENTED` |
| **AI-07** عد التوكنات وحساب التكلفة | حساب دقيق للتوكنات والتكلفة لكل نموذج | غائب للمزودين السحابيين (`generated_tokens: 0`) | `api/backend.py:854` | `NOT_IMPLEMENTED` |
| **AI-08** إدارة السياق وسجل المحادثة | تمرير التاريخ والذاكرة وRAG للنموذج | الوضع العصبي الافتراضي يتجاهل السجل والذاكرة وRAG تماماً! | `api/backend.py:781-791` | `BROKEN` |
| **AI-09** إدارة القوالب والتعليمات (`Prompts`) | قوالب منظمة ذات إصدارات | نصوص مبعثرة ومكررة بين الخادم والمتصفح | `ui/index.html:1875`, `web_search.py:675` | `PARTIALLY_IMPLEMENTED` |
| **AI-10** تصفية المحتوى وحارس حقن الأوامر | فحص أمني موحد قبل وبعد كل استدلال | لا يعمل في مسار التوليد العصبي الافتراضي! | `api/backend.py:758-931` (`PoC 3`) | `BROKEN` |
| **DB-01** مخطط PostgreSQL والعلاقات والفهارس | جداول علائقية بمفاتيح أجنبية وفهارس | `SQLite` بدون أي مفتاح أجنبي أو فهرس ثانوي في الإنتاج | `deployment/production.py:44-80` | `CONFLICTING_DESIGN` |
| **DB-02** ترحيلات قاعدة البيانات (`Migrations`) | ملفات ترحيل إصدارية قابلة للتطبيق والتراجع | غير موجودة (`CREATE TABLE IF NOT EXISTS` فقط) | `api/backend.py:53, 235` | `NOT_IMPLEMENTED` |
| **DB-03** تجمع الاتصالات (`Connection Pooling`) | إدارة اتصالات فعالة محدودة السقف | فتح وإغلاق ملف `sqlite3` جديد مع كل عملية | `api/backend.py:43, 225` | `NOT_IMPLEMENTED` |
| **DB-04** استمرارية `SQLite WAL` والنسخ المحلي | حفظ الجلسات ونسخ احتياطي ذري مع فحص التكامل | منفذ ومختبر عبر `ProductionDatabase` | `deployment/production.py:25-140`, `test_stage_j` | `IMPLEMENTED_AND_VERIFIED` |
| **DB-05** التوفر العالي `PostgreSQL HA` + `PITR` | تكرار متزامن/شبه متزامن واستعادة زمنية | غير موجود | — | `NOT_IMPLEMENTED` |
| **DB-06** بث `SSE` الحقيقي وحفظ تسلسل الأحداث | `text/event-stream` + جدول `stream_events` | يعيد JSON مجمّعاً دفعة واحدة | `api/backend.py:902-913` | `NOT_IMPLEMENTED` |
| **DB-07** استئناف وإعادة البث (`Last-Event-ID`) | دعم Replay / Resume / Re-execute ومنع التكرار | غير موجود | — | `NOT_IMPLEMENTED` |
| **DB-08** نبضات البث وملكية التدفق وانقطاع العميل | Heartbeats + فحص ملكية + كشف انقطاع TCP | غير موجود | — | `NOT_IMPLEMENTED` |
| **QUOTA-01** جداول `quota_periods` و`reservations` و`ledger` | الجداول الثلاثة بالقيود والفهارس | غير موجودة | — | `NOT_IMPLEMENTED` |
| **QUOTA-02** قيد `used + reserved <= quota_limit` | قيد قاعدة بيانات ومنطق معاملة ذري | غير موجود | — | `NOT_IMPLEMENTED` |
| **QUOTA-03** الحجز الذري المسبق (`Reserve`) | حجز الرصيد قبل استدعاء المزود | غير موجود | — | `NOT_IMPLEMENTED` |
| **QUOTA-04** التأكيد الذري (`Confirm`) وتجاوز الحجز | تسوية الاستهلاك الفعلي ومعالجة التجاوز | غير موجود | — | `NOT_IMPLEMENTED` |
| **QUOTA-05** التحرير الذري (`Release`) | إرجاع الرصيد المحجوز عند الفشل أو الإلغاء | غير موجود | — | `NOT_IMPLEMENTED` |
| **QUOTA-06** إنهاء الحجوزات المنتهية ذرياً (`Expire`) | مهمة دورية ذرية لتنظيف الحجوزات العالقة | غير موجود | — | `NOT_IMPLEMENTED` |
| **QUOTA-07** الحصص اليومية والشهرية والطلبات المتزامنة | حجز مزدوج يومي/شهري وسقف تزامن | غير موجود | — | `NOT_IMPLEMENTED` |
| **QUOTA-08** عدم تكرار القيود والتعديلات الإدارية | مفاتيح عدم تكرار في الدفتر ومسار تعديل إداري | غير موجود | — | `NOT_IMPLEMENTED` |
| **SEC-01** الحماية من تصعيد الصلاحيات وRCE وXSS وSSRF | خلو النظام من ثغرات OWASP الحرجة | مصاب بـ Admin Escalation وRCE وSVG XSS وSSRF | `backend.py:593,691`, `index.html:1757`, `web_search.py:326` | `BROKEN` |
| **SEC-02** الحماية من حقن SQL (`SQL Injection`) | استعلامات معلمية (`Parameterized Queries`) | جميع استعلامات `SQLite` تستخدم معاملات `?` بأمان | `api/backend.py`, `memory_and_rag.py` | `IMPLEMENTED_AND_VERIFIED` |
| **SEC-03** سياسات CORS وCSP وترويسات الأمان | مطابقة دقيقة للنطاقات وCSP بلا `unsafe-inline` | ثغرة بادئة `localhost`، و`unsafe-inline`، ونقص `firebase.json` | `api/backend.py:517-526`, `firebase.json:14` | `PARTIALLY_IMPLEMENTED` |
| **SEC-04** مصادقة الخدمات الداخلية `HMAC + Nonce` | توقيع HMAC + طابع زمني + منع إعادة استخدام Nonce | غير موجود | — | `NOT_IMPLEMENTED` |
| **SEC-05** تشفير `mTLS` المتبادل بين الخدمات | تحقق متبادل من شهادات الخادم والعميل | TLS 1.3 أحادي الجانب فقط | `deployment/production.py:192-205` | `NOT_IMPLEMENTED` |
| **SEC-06** إدارة الأسرار وتنقيح السجلات | عدم تخزين مفاتيح بالكوكيز/الروابط وتنقيح السجلات | مفتاح Gemini بالكوكي وبالرابط `?key=`؛ دالة التنقيح غير مستخدمة | `ui/index.html:1040`, `web_search.py:687`, `security/audit.py:15` | `PARTIALLY_IMPLEMENTED` |
| **SEC-07** أمان رفع الملفات | حدود حجم وفحص نوع وحماية من Zip Bomb/XXE | قراءة غير محدودة وفك ضغط وتحليل XML غير محمي | `memory_and_rag.py:19-54`, `production.py:251` | `BROKEN` |
| **SEC-08** الخصوصية والموافقة قبل النقل الخارجي | عدم إرسال بيانات المستخدم لطرف ثالث دون إذن | إرسال صامت لـ `text.pollinations.ai` | `ui/index.html:2078`, `web_search.py:715` | `BROKEN` |
| **SEC-09** تصدير وحذف بيانات المستخدم بالكامل | مسار تصدير + حذف شامل لكل الجداول والتوكنات | لا يوجد تصدير؛ الحذف ينسى مستندات RAG ولا يبطل التوكن | `api/backend.py:633-641` (`PoC 2`) | `PARTIALLY_IMPLEMENTED` |
| **SEC-10** تعمية الهوية بـ HMAC وسجلات التدقيق والحوادث | HMAC للمعرّفات + جداول `audit_logs` و`security_incidents` | `sha256` غير مملح لاسم المستخدم؛ غياب جداول التدقيق | `api/backend.py:93` | `NOT_IMPLEMENTED` |
| **INFRA-01** حاويات Docker المحصنة | بناء متعدد المراحل، مستخدم غير جذري، `.dockerignore` | يعمل كـ `root` وينسخ `140+ MB` لغياب `.dockerignore` | `Dockerfile:1-9` | `PARTIALLY_IMPLEMENTED` |
| **INFRA-02** بيئة Docker Compose المتكاملة | تشغيل جميع الخدمات وقواعد البيانات محلياً | غير موجود | — | `NOT_IMPLEMENTED` |
| **INFRA-03** أنابيب CI/CD المحمية ببوابات فحص | تشغيل الاختبارات والفحص الأمني قبل النشر | نشر فوري لـ Firebase بدون أي اختبار | `.github/workflows/firebase-hosting-merge.yml` | `PARTIALLY_IMPLEMENTED` |
| **INFRA-04** الوكيل العكسي وCloudflare وHTTPS | إعداد وكيل عكسي وحماية حافة | TLS محلي وإعداد Render/Firebase أساسي فقط | `render.yaml`, `firebase.json` | `PARTIALLY_IMPLEMENTED` |
| **INFRA-05** خادم Redis للتخزين المؤقت والتنسيق | تكامل Redis لمحدد المعدل وNonce والجلسات | غير موجود | — | `NOT_IMPLEMENTED` |
| **INFRA-06** طوابير BullMQ والـ Transactional Outbox | معالجة خلفية موثوقة للأحداث | غير موجود | — | `NOT_IMPLEMENTED` |
| **INFRA-07** التعافي من الكوارث وتشفير النسخ الخارجي | نسخ احتياطي خارجي مشفر واختبار استعادة دوري | نسخ `SQLite` محلي غير مشفر فقط | `deployment/production.py:90-135` | `PARTIALLY_IMPLEMENTED` |
| **INFRA-08** نزاهة حزم الإصدارات وبصمات SHA-256 | تطابق 100% للبصمات وتكوينات النماذج | فشل 3 بصمات في `v1.2.0/SHA256SUMS.txt` وتضارب حجم النموذج | `releases/v1.2.0/SHA256SUMS.txt` | `BROKEN` |
| **TEST-01** اختبارات الوحدات للمكونات الأساسية | نجاح اختبارات الوحدات المعزولة | `250` اختبار وحدات ناجح للمُرمِّز والمحول والبيانات | تشغيل `pytest` المعزول (`task-94`) | `IMPLEMENTED_AND_VERIFIED` |
| **TEST-02** نجاح حزمة الاختبارات على استنساخ نظيف | `0` فشل عند استنساخ المستودع | **`11` اختباراً فاشلاً** بسبب غياب ملفات `.gitignore`؛ واختبارات تقرأ JSON جاهزاً | `task-94` (`11 failed, 250 passed, 1 skipped`) | `BROKEN` |
| **TEST-03** اختبارات E2E في متصفح حقيقي | Playwright/Cypress يختبر تفاعل الواجهة الفعلي | غير موجود (فحص نصي ثابت في `ui/chat_app.py`) | `ui/chat_app.py:19-49` | `NOT_IMPLEMENTED` |
| **TEST-04** اختبارات العقود والاختبارات الأمنية المضادة | اختبارات شاملة للثغرات وعقود المزودين | الاختبار الأمني يفشل في كشف 5 ثغرات P0/P1 ويكسر نفسه بالوضع العصبي | `api/security_performance.py`, `security/audit.py:183` | `BROKEN` |
| **TEST-05** اختبارات الحمل والتزامن العالي | اختبارات حمل حقيقية لآلاف المستخدمين | اختبار مصغر لـ 16 طلباً فقط | `api/security_performance.py:110-114` | `PARTIALLY_IMPLEMENTED` |
| **MON-01** المراقبة القياسية وتتبع الأخطاء | Prometheus + Grafana + AlertManager + Sentry | عداد `SystemMonitor` محلي غير منشور عبر API | `deployment/production.py:208-231` | `PARTIALLY_IMPLEMENTED` |
| **MON-02** كفاءة استعلامات وفهارس قاعدة البيانات | استعلامات مفهرسة بدون تحميل كامل بالذاكرة | غياب الفهارس + تحميل كامل الجلسات للذاكرة + `INSERT` لكل طلب | `api/backend.py:256-278`, `production.py:221` | `BROKEN` |
| **MON-03** تزامن البث والإدخال/الإخراج غير الحاجز | بنية غير متزامنة تتحمل آلاف الاتصالات | خادم خيوط متزامن حاجز | `deployment/production.py:294` | `CONFLICTING_DESIGN` |
| **MON-04** استراتيجية التخزين المؤقت وحدود الموارد | حدود صارمة للذاكرة وتفريغ المفاتيح القديمة | تسرب مفاتيح في `RateLimiter._events` وبلا تخزين مؤقت مشترك | `api/backend.py:196-209` | `PARTIALLY_IMPLEMENTED` |
