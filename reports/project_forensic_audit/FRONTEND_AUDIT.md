# تدقيق الواجهة الأمامية (`FRONTEND_AUDIT.md`)

يفحص هذا التقرير ملفات الواجهة الأمامية في المجلد `ui/` (وعلى رأسها [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html)) مقابل متطلبات **JEBREX AI v1.3**.

---

## 1. تقييم مكدس الواجهة الأمامية الأساسي

| المتطلب | المطلوب في المواصفات | الموجود فعلياً | الدليل | التقييم |
|---|---|---|---|---|
| Next.js App Router | هيكل صفحات ومكونات خادم/عميل وBFF | صفحة HTML ثابتة وحيدة (`3,074` سطراً) | `ui/index.html:1-3074` | `CONFLICTING_DESIGN` |
| TypeScript | فحص أنواع صارم (`strict: true`) | JavaScript غير مُنمّط داخل وسم `<script>` | `ui/index.html:1069-3072` | `NOT_IMPLEMENTED` |
| Tailwind CSS + shadcn/ui | نظام تصميم معياري ومكونات قياسية | CSS مخصص داخل `<style>` (`~780` سطراً) | `ui/index.html:38-817` | `CONFLICTING_DESIGN` |

---

## 2. فحص الوظائف والمكونات التفصيلي

### 2.1 واجهة المصادقة والجلسات (`Authentication UI & Session Handling`)
- **المفقود بالكامل (`FND-025`):**
  - لا توجد شاشة تسجيل دخول (`Login`)، ولا تسجيل حساب (`Register`)، ولا زر تسجيل دخول عبر Google OAuth، ولا زر تسجيل خروج (`Logout`)، ولا زر حذف الحساب (`DELETE /api/v1/users/me`)، ولا تصدير البيانات!
  - عند فتح الصفحة، تستدعي `ensureAuthenticated()` ([index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L1286-L1316)) المسار `/api/v1/auth/guest` بصمت وتخزن التوكن في `document.cookie` لمدة 7 أيام (`setCookie("nourai_token", authToken, 7)`).
  - إذا فشل الاتصال بالخادم (أو عند الفتح من `web.app`)، تتحول الواجهة تلقائياً إلى جلسة متصفح وهمية (`authToken = "local-browser-session"`).

### 2.2 واجهة المحادثة والبث التدريجي (`Chat & Streaming Interface`)
- **الموجود فعلياً ويعمل:**
  - دعم كامل للغات الثلاث (`العربية RTL`، `English LTR`، `Français LTR`) وتبديل المظهر الليلي/النهاري، وقائمة جانبية للمحادثات مع البحث والتثبيت (`Pin`) وإعادة التسمية والحذف، وأزرار نسخ الإجابة والاستماع الصوتي وحفظ المفضلة.
- **عيوب جوهرية في البث (`FND-009`):**
  - دالة `sendStreamingMessage()` ([index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L2644-L2688)) تنتظر اكتمال الاستجابة بالكامل عبر `const payload = await response.json()` ثم تحاكي الطباعة محلياً بحلقة `setTimeout(r, 12)`! لا يوجد استهلاك `ReadableStream` ولا `EventSource` ولا `Last-Event-ID`.

### 2.3 الأخطاء البرمجية القاتلة والعناصر غير المكتملة المكتشفة في `ui/index.html`

1. **انهيار وقت التشغيل بسبب استدعاء دالة غير موجودة (`P0` — `FND-006`):**
   - في السطر `2002` من [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L1996-L2004):
     ```javascript
     const NourAISelfChecker = {
       verify(answer) {
         ...
         return cleanAnswerFormat(out); // خطأ! الدالة المعرّفة في السطر 1619 اسمها cleanAnswerText
       }
     };
     ```
   - الدالة `cleanAnswerFormat` **غير معرّفة في كامل الملف** (`cleanAnswerText` هي المعرّفة في السطر `1619`). بمجرد عودة رد ناجح من `callCloudLLM` في السطر `2579`، يرمي المتصفح `ReferenceError: cleanAnswerFormat is not defined` ويفشل عرض الإجابة للمستخدم!
2. **عنصر واجهة ميت لقائمة المستندات المرفوعة (`#rag-docs-list` — `FND-032`):**
   - يوجد العنصر `<div id="rag-docs-list">` في لوحة الإعدادات ([index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L1047))، لكن دالة `refreshMemoriesAndDocs()` ([index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L2882-L2893)) تجلب `/api/v1/memories` فقط **ولا تستدعي `GET /api/v1/documents` ولا تحدّث `#rag-docs-list` إطلاقاً**، كما لا يوجد زر لحذف مستند مرفوع (`DELETE /api/v1/documents/{id}`).
3. **إخفاء مصدر الرد الفعلي عند التبديل الصامت:**
   - في السطر `850`، المؤشر `#stream-status-indicator` مخفي دائماً (`display:none`) ولا يتم تحديثه في أي مكان داخل الكود.
4. **ابتلاع الأخطاء الشبكية بصمت:**
   - عشرات الكتل `catch (e) {}` الفارغة ([index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L2070)) تخفي فشل المزودين أو فشل قراءة الذاكرة دون إشعار واضح.

### 2.4 التحقق من المدخلات وإمكانية الوصول (`Validation & Accessibility`)
- **التحقق من المدخلات:** حقل `#prompt-input` لا يطبق حد `maxlength="4000"` المطابق لقيد الخادم (`api/backend.py:762`)، ولا يفحص حجم الملفات المرفوعة قبل تحويلها إلى `Base64` في الذاكرة (`handleFileUpload` في السطر `2956`).
- **إمكانية الوصول (`Accessibility`):** توجد سمات `aria-label` و`aria-live="polite"`، لكن النوافذ المنبثقة (`#live-canvas-modal` و`#settings-panel`) تفتقر إلى `role="dialog"` و`aria-modal="true"` وحجز التركيز (`Focus Trap`) ودعم زر `Escape`.

### 2.5 ثغرات أمان الواجهة الأمامية وترويسات الحماية (`XSS & Security Headers`)
1. **ثغرة `XSS` مباشرة عبر حقن `<svg>` (`P0` — `FND-004`):**
   - في [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L1757):
     `const inlineSvg = lang === "svg" && code.trim().startsWith("<svg") ? '<div style="margin:0.5rem 0;">' + code + '</div>' : "";`
   - يتم تمرير `code` دون أي تعقيم إلى `targetEl.innerHTML`! أي كتلة كود ```` ```svg ```` تحتوي على `<svg onload="...">` تنفذ JavaScript خبيثاً فوراً في سياق الصفحة.
2. **تخزين مفتاح `Gemini API` في `document.cookie` (`P1` — `FND-013`):**
   - في [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L1040): `onchange="setCookie('nourai_gemini_key', this.value, 30)"` يرسل مفتاح المستخدم السري تلقائياً مع كل طلب HTTP، ويجعله عرضة للسرقة الفورية عبر ثغرة الـ `XSS` أعلاه.
3. **تحميل مكتبة خارجية بدون بصمة تكامل (`SRI`):**
   - في [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L2938)، يتم حقن `pdf.min.js` ديناميكياً من `cdnjs.cloudflare.com` بدون خاصية `integrity` (`Subresource Integrity`).
4. **غياب `Content-Security-Policy` و`HSTS` في `firebase.json`:**
   - ملف [firebase.json](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/firebase.json#L12-L20) يضبط 4 ترويسات فقط ولا يضبط `Content-Security-Policy` أو `Strict-Transport-Security`.
