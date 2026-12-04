# تدقيق المعمارية الهندسية (`ARCHITECTURE_AUDIT.md`)

يفحص هذا التقرير معمارية المشروع الفعلية مقارنةً بالمعمارية المعتمدة لمنصة **JEBREX AI v1.3** ومبادئ هندسة النظم الموزعة.

---

## 1. مقارنة المعمارية المعتمدة مقابل المنفذة فعلياً

```mermaid
flowchart TD
    subgraph Target["المعمارية المطلوبة (JEBREX AI v1.3)"]
        Browser1["المتصفح"] --> NextBFF["Next.js App Router (BFF + Auth Cookies + SSR)"]
        NextBFF -->|"HMAC + Nonce + mTLS"| ExpressAPI["Node.js + Express + TypeScript API"]
        ExpressAPI --> PG[("PostgreSQL HA + Quotas + Outbox")]
        ExpressAPI --> Redis[("Redis Cache & Rate Limits")]
        ExpressAPI --> Providers["AI Provider Adapters (AbortSignal + Failover)"]
        OutboxWorker["BullMQ Workers"] <--> PG
        OutboxWorker <--> Redis
    end

    subgraph Actual["المعمارية المنفذة فعلياً (NourAI v1.2.0)"]
        Browser2["المتصفح: ui/index.html (3,074 سطراً)"]
        Browser2 -->|"Fetch JSON (بدون BFF)"| PyHTTP["ThreadingHTTPServer + NourAIBackend (Python)"]
        Browser2 -->|"اتصال مباشر من المتصفح!"| ExtAPIs["Pollinations AI / Gemini / Wikipedia"]
        PyHTTP --> SQLite[("SQLite محلية + قواميس RAM")]
        PyHTTP --> NanoGPT["PyTorch Nano/Small GPT (CPU)"]
        PyHTTP -->|"urlopen مباشر"| ExtAPIs
    end
```

---

## 2. تقييم المحاور المعمارية العشرة

### 2.1 حدود الواجهة الأمامية والخلفية (`Frontend / Backend Boundaries`)
- **الواقع الفعلي:** الحدود مخترقة بالكامل. ملف [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L1887-L2592) يعيد تنفيذ منطق الخادم داخل المتصفح (`NourAILongTermMemory`, `NourAIReasoningEngine`, `callCloudLLM`, `generateBrowserReply`) ويتحدث مباشرة مع `generativelanguage.googleapis.com` و`text.pollinations.ai` و`wikipedia.org`، ويخزن مفتاح `Gemini API` في الكوكيز.
- **الأثر:** استحالة فرض الحصص (`Quotas`)، أو إخفاء مفاتيح المزودين، أو توحيد سجلات التدقيق والأمان.

### 2.2 معمارية `BFF` (`Backend-for-Frontend`)
- **الواقع الفعلي:** **غائبة كلياً (`NOT_IMPLEMENTED`)**. عند النشر على Firebase Hosting (`firebase.json`)، تُقدَّم `ui/index.html` كملف ثابت بحت بدون خادم وسيط، فتفعل الدالة `activateServerlessFallback()` ([index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L1266-L1274)) وتعمل بدون خادم خلفي أصلاً.

### 2.3 مسؤوليات الخدمات (`Service Responsibilities`)
- **الجانب الإيجابي:** طبقات تعلم الآلة (`tokenizer/` → `model/` → `datasets/` → `training/` → `evaluation/`) مقسمة بمسؤوليات واضحة ومستقلة.
- **الجانب السلبي:** ملف [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L31-L1050) ينتهك مبدأ المسؤولية الواحدة (`SRP`)؛ إذ يجمع إدارة المستخدمين، التشفير، تحديد المعدل، الجلسات، توجيه المسارات، تشغيل أكواد بايثون الفرعية (`subprocess.run`)، وتوليد تقارير التدقيق في ملف واحد.

### 2.4 الاتصال الداخلي (`Internal Communication`)
- **الواقع الفعلي:** استدعاءات دوال بايثون متزامنة داخل نفس العملية (`In-Process Function Calls`)؛ لا يوجد اتصال داخلي مؤمّن بـ `HMAC + Nonce` أو `mTLS` لأن النظام يعمل كعملية أحادية (`Monolith Process`).

### 2.5 اتجاه الاعتماديات والاعتماديات الدائرية (`Dependency Direction & Circular Dependencies`)
- **الفحص الفعلي:** لا توجد اعتماديات دائرية (`0 Circular Imports`) بين حزم بايثون، غير أن هناك تكراراً وكوداً ميتاً: وحدة [engines.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/nourai/engines.py#L1-L268) (`NourAIPlatform`) أُضيفت في الالتزام `8b5b41e` دون ربطها بـ `api/backend.py` أو `run_nourai.py`، كما أن `deployment/release_and_lifecycle.py` يستورد `scripts/rollback_release.py` عكسياً داخل الدالة (` السطر 545`).

### 2.6 إدارة الإعدادات (`Configuration Management`)
- **الواقع الفعلي:** منقسمة وغير موحدة:
  - إعدادات التدريب مضبوطة بصرامة في [configuration.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/configs/configuration.py#L10-L119).
  - إعدادات الخادم والأمان مبعثرة بين `os.environ.get("NOURAI_SECRET_KEY")`، وملف `.jwt_secret` النصي في `run_nourai.py:116`، وقائمة النطاقات الثابتة `allowed_origins` في `api/backend.py:512-516`، وإعدادات الكوكيز في المتصفح.

### 2.7 معالجة الأخطاء (`Error Handling`)
- **الواقع الفعلي:** تفتقر إلى معالج أخطاء مركزي (`Global Error Middleware`):
  - في [production.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/deployment/production.py#L250-L261)، إذا أرسل العميل JSON تالفاً أو `Content-Length` غير رقمي، تنهار دالة `_dispatch` باستثناء غير معالج دون إرجاع رمز خطأ JSON منظم.
  - في [web_search.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/nourai/web_search.py#L705-L733)، تُبتلع جميع أخطاء الشبكة والمزودين بصمت (`except Exception: pass`).

### 2.8 قابلية التوسع (`Scalability`) ونقاط الفشل المفردة (`Single Points of Failure`)
- **نقاط الفشل المفردة (`SPOFs`):**
  1. **عملية بايثون وحيدة بذاكرة محلية:** `UserManager._users` و`SessionManager._sessions` يحمّلان الجلسات والمستخدمين في قواميس الذاكرة عند الإقلاع ولا يعيدان المزامنة مع أي عقدة أخرى.
  2. **إشارة إيقاف عالمية وحيدة (`InferenceEngine._stop_event`):** مستخدم واحد يوقف توليد مستخدم آخر.
  3. **ملف `SQLite` محلي وحيد:** قفل كتابة واحد (`Single Writer Lock`) مع إدراج متزامن في `prod_metrics` عند كل طلب HTTP.
  4. **استضافة Render المجانية بدون قرص دائم:** ضياع قاعدة البيانات عند كل إعادة نشر أو خمول للحاوية.

### 2.9 تشتت الفروع وتضارب هوية المشروع (`Git Branch Divergence`)
- رصد التدقيق ثلاث نسخ متوازية غير مدمجة في المستودع نفسه (`NourAI v1.2.0` على `main`، و`JABRIX AI v3.7` على `dev/v3.7`، و`Jebrex AI` على `comprehensive_project_audit`). استمرار العمل دون حسم خط الأساس المعماري يضاعف الديون التقنية ويمنع الإغلاق الهندسي السليم.
