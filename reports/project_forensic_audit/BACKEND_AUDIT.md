# تدقيق الواجهة الخلفية وواجهات API (`BACKEND_AUDIT.md`)

يفحص هذا التقرير جميع مسارات الواجهة الخلفية في [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py) ومشغّل الخادم الحي في [production.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/deployment/production.py) بلا استثناء.

---

## 1. تقييم مكدس الخادم والوسائط (`Middleware & Stack`)

- **المطلوب في مواصفات `JEBREX AI v1.3`:** `Node.js` + `Express` + `TypeScript` مع وسائط معيارية للتحقق والتوثيق وتتبع الطلبات (`Request Tracing`) وعدم التكرار (`Idempotency`) والمعاملات الذرية.
- **الموجود فعلياً:** خادم بايثون قياسي `ThreadingHTTPServer` في `deployment/production.py:294` يمرر الطلبات إلى دالة شرطية طويلة `NourAIBackend.handle_request` (`api/backend.py:496-934`).

---

## 2. الجرد الجنائي الشامل لجميع المسارات (`100% Endpoint Inventory`)

تم فحص جميع المسارات الـ **21** الموجودة في `NourAIBackend.handle_request`:

| # | الطريقة والمسار | مصادقة؟ | خاضع لـ Rate Limit؟ | موثق في OpenAPI؟ | نتيجة الفحص الجنائي والمشاكل المكتشفة |
|---:|---|:---:|:---:|:---:|---|
| 1 | `OPTIONS /*` | لا | لا | لا | يعيد `204`؛ يعاني من ثغرة تجاوز بادئة `Origin` (`http://localhost.evil.com` — `FND-015`) |
| 2 | `GET /` | لا | لا | لا | يقدم محتوى `ui/index.html` عند توفر `ui_html_provider` |
| 3 | `GET /googleba5e2e501ed82fe6.html` | لا | لا | لا | ملف تحقق Google Search Console ثابت |
| 4 | `GET /icon.svg` | لا | لا | لا | يقرأ `ui/icon.svg` من القرص في كل طلب بدون تخزين مؤقت |
| 5 | `GET /robots.txt` | لا | لا | لا | يعيد نص `Allow: /` يختلف عن محتوى `ui/robots.txt` (الذي يضم `Sitemap`) |
| 6 | `GET /manifest.json` | لا | لا | لا | يعيد JSON مضمناً يختلف جزئياً عن ملف `ui/manifest.json` |
| 7 | `GET /api/v1/health` | لا | لا | نعم | يعيد حالة الذاكرة وعدد معاملات النموذج المحمّل |
| 8 | `GET /api/v1/openapi.json` | لا | لا | نعم | **ناقص (`FND-027`):** يغفل 6 مسارات فعلية ويخلو تماماً من مخططات `requestBody` و`responses` |
| 9 | `POST /api/v1/users/register` | لا | **لا (`FND-014`)** | نعم | **ثغرة P0 حرجة (`FND-002`):** يقبل `"role": "admin"` من أي مستخدم مجهول! غير محمي بمحدد المعدل |
| 10 | `POST /api/v1/auth/token` | لا | **لا (`FND-014`)** | نعم | **ثغرة P1 (`FND-013`, `FND-014`):** غير محمي ضد تخمين كلمات المرور؛ يصدر كوكي بدون `HttpOnly` أو `Secure` |
| 11 | `POST /api/v1/auth/guest` | لا | نعم (جزئياً) | نعم | يعتمد على `client_ip`، لكن `production.py:255` لا يمرر `client_ip` فتتشارك كل الشبكة عنوان `127.0.0.1`! |
| 12 | `DELETE /api/v1/users/me` | نعم | نعم | نعم | **ناقص (`FND-018`):** يحذف الجلسات والذكريات والمستخدم، لكنه **ينسى حذف مستندات RAG** ولا يبطل صلاحية التوكن! |
| 13 | `GET /api/v1/memories` | نعم | نعم | **لا** | يعيد ذكريات المستخدم؛ غير مدرج في `OpenAPI` |
| 14 | `POST /api/v1/memories` | نعم | نعم | **لا** | يضيف حقيقة نصية بدون حد أقصى لطول النص أو عدد الذكريات لكل مستخدم |
| 15 | `DELETE /api/v1/memories` | نعم | نعم | **لا** | يمسح ذكريات المستخدم؛ غير مدرج في `OpenAPI` |
| 16 | `GET /api/v1/documents` | نعم | نعم | **لا** | يعيد قائمة مستندات RAG؛ غير مستخدم في `ui/index.html` وغير موثق في `OpenAPI` |
| 17 | `POST /api/v1/documents` | نعم | نعم | **لا** | **ثغرة P1 (`FND-017`):** يقبل ملفات `Base64`/ZIP/XML بلا حد أقصى للحجم (خطر استنزاف الذاكرة وZip Bomb) |
| 18 | `DELETE /api/v1/documents/{doc_id}` | نعم | نعم | **لا** | يحذف مستند RAG؛ غير موصول بأي زر في الواجهة وغير موثق في `OpenAPI` |
| 19 | `POST /api/v1/code/run` | نعم (ضيف!) | نعم | **لا** | **ثغرة P0 كارثية (`FND-003`):** تنفيذ أوامر عن بُعد (`RCE`) عبر `subprocess.run` بتجاوز تافه لقائمة الحظر! |
| 20 | `GET / POST /api/v1/sessions` و`GET / PATCH / DELETE / POST .../rename` على `/api/v1/sessions/{id}` | نعم | نعم | جزئياً (`/rename` غير موثق) | يعمل مع عزل `user_id`، لكن بدون فهارس `SQLite` وبدون ترقيم صفحات (`Pagination`) |
| 21 | `POST /api/v1/chat`، `POST /api/v1/chat/stream`، `POST /api/v1/chat/stop`، `GET /api/v1/admin/users` | نعم | نعم | جزئياً (`/admin/users` غير موثق) | `/chat/stream` يعيد JSON مجمّعاً لا SSE؛ `/chat/stop` يوقف التوليد عالمياً لكل المستخدمين؛ `/chat` يتجاهل السجل والذاكرة في الوضع العصبي |

---

## 3. تحليل الفجوات الهندسية في الخادم الخلفي

### 3.1 غياب تمرير عنوان العميل الحقيقي (`client_ip`) في الخادم الحي (`FND-014`)
في [production.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/deployment/production.py#L255-L261):
```python
status_code, resp_headers, payload = backend.handle_request(
    method,
    self.path,
    headers=req_headers,
    body=body,
    ui_html_provider=lambda: ui_html,
)
```
المعامل `client_ip` محذوف من الاستدعاء، فيأخذ القيمة الافتراضية `"127.0.0.1"` لجميع الزوار الحقيقيين! نتيجةً لذلك:
1. إذا استهلك زائر واحد 30 طلب `/api/v1/auth/guest` خلال دقيقة، **يُحظر جميع زوار الموقع الجدد حول العالم** بخطأ `429 Too Many Requests`!
2. لا يوجد أي تعامل آمن مع ترويسة `X-Forwarded-For` خلف الوكيل العكسي (`Cloudflare` / `Render`).

### 3.2 أخطاء التحقق من المدخلات واستثناءات غير معالجة (`FND-017`, `FND-026`)
1. **قراءة غير محدودة لجسم الطلب:** `length = int(self.headers.get("Content-Length", "0")); raw_body = self.rfile.read(length)` (`production.py:251-252`) يسمح بإرسال طلب حجمه مئات الميجابايتات واستنزاف ذاكرة الخادم (`OOM`).
2. **غياب معالجة `json.JSONDecodeError` و`ValueError`:** إرسال JSON غير صالح إلى الخادم الحي أو إرسال `"temperature": "abc"` في `/api/v1/chat` (`api/backend.py:796`) يرفع استثناءً غير ملتقط يقطع اتصال TCP دون استجابة `400 Bad Request`.

### 3.3 غياب السجلات وتتبع الطلبات وعدم التكرار (`Logging, Tracing & Idempotency`)
- **السجلات (`Logging`):** الدالة `log_message` في `production.py:246` معطلة صراحةً (`return`)، ولا يوجد سجل JSON منظم للأحداث أو الأخطاء.
- **تتبع الطلبات (`Request Tracing`):** لا يتم توليد أو تمرير `X-Request-ID` أو `trace_id`.
- **عدم التكرار (`Idempotency`):** إعادة محاولة الشبكة لطلب `POST /api/v1/chat` تكرر إدراج رسالة المستخدم في الجلسة وتعيد التوليد دون مفتاح عدم تكرار (`Idempotency-Key`).
