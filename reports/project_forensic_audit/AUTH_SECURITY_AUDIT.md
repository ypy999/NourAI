# تدقيق المصادقة والجلسات والأمان والخصوصية (`AUTH_SECURITY_AUDIT.md`)

يغطي هذا التقرير المراجعة الدفاعية الشاملة للمصادقة والجلسات (`القسم 5.D`)، والأمان السيبراني (`القسم 5.I`)، وهندسة الخصوصية (`القسم 5.J`).

---

## 1. تدقيق المصادقة وإدارة الجلسات (`Authentication & Sessions`)

| العنصر المطلوب (`v1.3`) | الحالة في الكود الفعلي | الدليل والتحليل الجنائي |
|---|---|---|
| **Google OAuth 2.0 + Authorization Code + PKCE** | `NOT_IMPLEMENTED` | لا يوجد أي مسار `/auth/google` أو `/callback` أو توليد `code_verifier`/`code_challenge` |
| **OAuth Transaction Cookies (`state`, `nonce`) & ID Token Verification** | `NOT_IMPLEMENTED` | غائب بالكامل |
| **JWT RS256 (مفاتيح غير متماثلة)** | `CONFLICTING_DESIGN` | `AuthManager` (`api/backend.py:149-187`) يبني توكناً مخصصاً من جزأين `{base64}.{hmac_sha256}` بمفتاح متماثل واحد |
| **Access Token + Refresh Token** | `PARTIALLY_IMPLEMENTED` | يوجد توكن وصول واحد فقط صالح لمدة ساعة (`ttl_seconds=3600`)؛ لا يوجد `Refresh Token` |
| **Token Rotation + `token_rotations` + Grace Period + Reuse Detection** | `NOT_IMPLEMENTED` | لا يوجد جدول `token_rotations` ولا عائلات جلسات (`Session Families`) ولا فترة سماح للطلبات المتزامنة |
| **Session Revocation (إبطال الجلسات وتسجيل الخروج)** | `BROKEN` | لا يوجد مسار تسجيل خروج ولا قائمة إبطال؛ أثبت الفحص الحي (`PoC 2`) أن توكن المستخدم المحذوف عبر `DELETE /api/v1/users/me` يظل صالحاً ويعمل! |
| **تجزئة كلمات المرور (`PBKDF2-HMAC-SHA256`)** | `IMPLEMENTED_AND_VERIFIED` | منفذ بشكل سليم بـ `100,000` تكرار وملح عشوائي `16` بايت ومقارنة زمن ثابت `hmac.compare_digest` (`api/backend.py:91-124`) |
| **أمان الكوكيز و`CSRF Protection`** | `BROKEN` | الترويسة `Set-Cookie: nourai_token=...; Path=/; SameSite=Lax; Max-Age=604800` تفتقر إلى `HttpOnly` و`Secure`، وتتعرض لـ `CSRF` في العمليات الحساسة لأن `_authenticate` يقبل الكوكي تلقائياً بدون رمز `CSRF` |

---

## 2. المراجعة الدفاعية للأمان السيبراني (`OWASP Top 10 & Security Controls`)

### 2.1 الثغرات الحرجة والعالية المؤكدة بالدليل العملي

1. **`[P0 / OWASP A01]` تصعيد الصلاحيات المجهول إلى مدير (`FND-002`):**
   - **الموقع:** [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L588-L595).
   - **التفصيل:** يقرأ المسار العام `/api/v1/users/register` الحقل `role=str(body.get("role", "user"))` مباشرة من جسم الطلب العام دون أي تحقق.
   - **الإثبات الحي (`PoC 1`):** إرسال `{"username": "anon_attacker", "password": "Password123", "role": "admin"}` أعاد `201 Created` ومكّن الحساب من استدعاء `GET /api/v1/admin/users` بنجاح (`200 OK`).

2. **`[P0 / OWASP A03 & A05]` تنفيذ الأكواد عن بُعد (`RCE`) على الخادم (`FND-003`):**
   - **الموقع:** [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L683-L703).
   - **التفصيل:** ينفذ `/api/v1/code/run` الأمر `subprocess.run([sys.executable, "-I", "-c", code_str], timeout=4.0)` معتمداً على فحص نصي ساذج لـ 8 عبارات فقط (`"import subprocess"`, `"open("`, إلخ).
   - **الإثبات الحي (`PoC 5`):** الكود `print(__import__('os').name, len(__import__('os').environ))` تجاوز الفلتر وأعاد `200 OK` مع قراءة بيئة نظام التشغيل المضيفة بالكامل (بما فيها `NOURAI_SECRET_KEY` وأي مفاتيح سحابية).

3. **`[P0 / OWASP A03]` البرمجة النصية العابرة للمواقع (`XSS`) عبر وسوم `<svg>` (`FND-004`):**
   - **الموقع:** [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L1757).
   - **التفصيل:** دمج النص الخام `${code}` داخل `innerHTML` عند عرض كتل ```` ```svg ```` مع وجود `'unsafe-inline'` في `Content-Security-Policy` (`api/backend.py:521`) وغياب `CSP` تماماً في `firebase.json`.

4. **`[P0 / OWASP A10]` تزوير الطلبات من جانب الخادم (`SSRF`) (`FND-005`):**
   - **الموقع:** [web_search.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/nourai/web_search.py#L318-L350).
   - **التفصيل:** الدالة `_maybe_read_and_summarize_url` تستخرج أي رابط `http://` أو `https://` من سؤال المستخدم وتفتحه عبر `urlopen(req)` من الخادم مباشرة دون حظر عناوين الشبكة الداخلية (`127.0.0.1`, `10.0.0.0/8`, `169.254.169.254`) أو التحقق من إعادة التوجيه (`Redirects`).

5. **`[P1 / OWASP A05]` تجاوز التحقق من نطاق `CORS` (`FND-015`):**
   - **الموقع:** [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L517).
   - **التفصيل:** الشرط `origin.startswith("http://localhost") or origin.startswith("http://127.0.0.1")` يقبل أي نطاق خارجي خبيث يبدأ بهذه البادئة مثل `http://localhost.attacker.com`!

6. **`[P1 / OWASP A07]` غياب تحديد المعدل على المصادقة وتعداد الحسابات (`Account Enumeration` — `FND-014`):**
   - **الموقع:** [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L588-L609).
   - **التفصيل:** المساران `/api/v1/users/register` و`/api/v1/auth/token` يقعان قبل استدعاء `self.rate_limiter.allow` (السطر `628`)، مما يسمح بهجمات القوة الغاشمة غير المحدودة (`PoC 4`)، كما أن `/register` يعيد `"user already exists: <username>"` مما يكشف وجود الحسابات.

7. **`[P1]` غياب `HMAC + Nonce Replay Protection` و`mTLS` للاتصال الداخلي (`FND-019`):**
   - لا يوجد توقيع طلبات داخلية بـ `HMAC` مع `timestamp` و`nonce` لمنع إعادة الإرسال، ولا يوجد تحقق من شهادات العميل (`mTLS`).

8. **`[P1]` تجاوز حارس حقن الأوامر (`Prompt Injection`) في الوضع الافتراضي (`FND-016`):**
   - فلاتر `SAFETY_BLOCKLIST_PATTERNS` في `api/backend.py:439` تفحص 6 سلاسل فقط (`<script`, `drop table `...)، أما حارس `Prompt Injection` الفعلي (`nourai/capabilities.py:91`) فلا يُستدعى إطلاقاً عندما يعمل `/api/v1/chat` في وضعه العصبي الافتراضي (`PoC 3`).

9. **`[P1]` أمان رفع الملفات (`File Upload Security` — `FND-017`):**
   - `nourai/memory_and_rag.py:22-53` يفك ضغط `.docx` عبر `zipfile` و`.pdf` عبر `zlib.decompress` ويحلل XML عبر `xml.etree.ElementTree.fromstring` بدون سقف لحجم البيانات المفكوكة (`Zip Bomb`) أو حماية ضد توسع الكيانات (`XML Entity Expansion`).

---

## 3. تدقيق الخصوصية وحوكمة البيانات (`Privacy Engineering Audit`)

| محور الخصوصية | الحالة الفعلية في الكود | الفجوات والمخاطر المكتشفة |
|---|---|---|
| **جمع البيانات والموافقة (`Data Collection & Consent`)** | `BROKEN` | إرسال المحادثات والذكريات ومقتطفات المستندات الخاصة تلقائياً إلى `https://text.pollinations.ai/openai` (`ui/index.html:2078`, `web_search.py:715`) دون موافقة مسبقة، خلافاً لوصف المنتج بأنه محلي بالكامل |
| **تصدير بيانات المستخدم (`User Data Export`)** | `NOT_IMPLEMENTED` | لا يوجد مسار لتصدير بيانات المستخدم وجلساته وذكرياته بصيغة JSON قابلة للنقل (`GDPR Art. 20`) |
| **حذف بيانات المستخدم واتساق الحذف (`User Deletion Consistency`)** | `PARTIALLY_IMPLEMENTED` | `DELETE /api/v1/users/me` (`api/backend.py:633`) يحذف المستخدم والجلسات والذكريات، لكنه **يترك مستندات المستخدم ومقاطعها في `prod_rag_documents` و`prod_rag_chunks`** وسجلات `prod_feedback` والنسخ الاحتياطية دون حذف أو جدولة تطهير |
| **التعمية بـ HMAC (`Pseudonymization`)** | `NOT_IMPLEMENTED` | معرّف المستخدم يُشتق عبر `hashlib.sha256(username).hexdigest()[:12]` بدون مفتاح سري (`HMAC`)، مما يتيح عكسه بسهولة لأسماء المستخدمين الشائعة |
| **سجلات التدقيق والاستخدام والحوادث الأمنية (`Audit, Usage & Incident Logs`)** | `NOT_IMPLEMENTED` | لا توجد جداول لسجلات التدقيق أو الحوادث الأمنية؛ ودالة حجب الأسرار `redact_sensitive_text` (`security/audit.py:15`) غير مستخدمة في الخادم |
| **سياسة الاحتفاظ بالبيانات والنسخ الاحتياطية (`Data & Backup Retention`)** | `NOT_IMPLEMENTED` | لا توجد أتمتة لحذف الجلسات المنتهية أو تدوير النسخ الاحتياطية القديمة في `data/production/backups/` |

### المتطلبات التي تستلزم مراجعة قانونية متخصصة (`Legal Review Required`)
1. **الأساس القانوني لنقل البيانات عبر الحدود (`Cross-Border Data Transfer`):** إرسال نصوص ومستندات المستخدمين إلى خوادم خارجية (Google Gemini أو أي مزود بديل معتمد بعد إزالة Pollinations) يتطلب سياسة خصوصية ملزمة واتفاقيات معالجة بيانات (`DPA`).
2. **مدة الاحتفاظ بالنسخ الاحتياطية بعد طلب الحذف (`Right to Erasure vs Backup Retention`):** تحديد المهلة القانونية القصوى لتدوير النسخ الاحتياطية المشفرة بعد حذف الحساب وفق اللوائح المحلية و`GDPR` / نظام حماية البيانات الشخصية (`PDPL`).
3. **شروط ترخيص البيانات اللغوية عند الاستخدام التجاري:** التحقق القانوني من تراخيص مجموعات البيانات في حال تدريب نموذج تجاري (`CC0-1.0` مسموح تجارياً، بينما تتطلب مصادر مثل `WTO` و`QNL` مراجعة شروط الاقتباس والاستخدام التجاري الموثقة جزئياً في `reports/phase10/final_closure_v3/source_license_review.json`).
