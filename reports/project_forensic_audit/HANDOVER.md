# JEBREX AI — ENGINEERING EXECUTION HANDOVER (`HANDOVER.md`)

- **تاريخ آخر تحديث:** `2026-12-02T13:10:00+01:00`
- **الفرع البرمجي الحالي:** `project_forensic_audit` (انطلاقاً من الالتزام `65fd2cd`)
- **المواصفة المعمارية المعتمدة:** **`JEBREX AI Master Architecture v2.0.1` (`FREE-CREDITS LAUNCH MODE` — Pluggable Future Payments)**
- **الرابط الحي المنشور:** https://ypyai-95ca7.web.app

---

## 1. ملخص الإنجاز الشامل (`Phases 0–6 Completed`)

1. **`PHASE-0`:** الاحتواء الأمني وإصلاح خط الأساس (`271 passed, 0 failed, 1 skipped`).
2. **`PHASE-1`:** بناء مخطط الـ `14` جدولاً في `PostgreSQL 16` (`SQLAlchemy 2.0 Async` + `Alembic`) مع قيود `chk_wallet_conservation` وزنادات عدم قابلية التعديل لدفتر الأستاذ وسجلات التدقيق.
3. **`PHASE-2`:** تنفيذ الحسابات المستقلة (`Argon2id + Semaphore(4)`، توثيق البريد وصرف المنحة الترحيبية الذري لمرة واحدة `75.00 Credits`، جلسات `__Host-jebrex_sid`، حماية `CSRF` الثلاثية، وتحديد المعدل بـ `Redis 7 Lua`).
4. **`PHASE-3`:** اعتماد وضع الرصيد المجاني للإطلاق (`BILLING_MODE=free_credits`) مع إيقاف الدفع مؤقتاً وإبقاء محولات `Moyasar` و`Tap` جاهزة للمستقبل، وتنفيذ الحجز والتسوية الذرية والقسائم القابلة للإلغاء (`RBAC`) وعامل `Reaper`.
5. **`PHASE-4` و`PHASE-5`:** بناء `AI Inference Gateway` (`HMAC-SHA256 + Nonce`، تنقية التوكنات الخاصة لمنع تزوير الأدوار، عداد التوكنات ومعامل عدالة العربية `0.800`) ومنظومة المحادثات وبث `SSE` مع `Last-Event-ID` (`90s Ring Buffer`) والتسوية ثلاثية الحالات (`Zero-Fault Billing` عند أعطال `5xx`).
6. **`PHASE-6` والنشر الحي:** بناء واجهة **`Next.js 15 + TypeScript Strict + Tailwind CSS`** (`apps/web`) بثلاث لغات (`ar/en/fr` مع `RTL/LTR`) وعرض `Markdown` آمن خالٍ من `XSS`، ومحفظة الرصيد المجاني الحية واسترداد وإدارة القسائم، وتصديرها ونشرها حياً على Firebase Hosting (`https://ypyai-95ca7.web.app`).

---

## 2. خط الأساس التحققي (`Verified Test & Build Baseline`)
- **اختبارات الخادم الخلفي وبوابة الاستدلال (`apps/api/tests`):** **`19 passed, 3 skipped` (`0 warnings`)**.
- **فحص الأنواع وبناء الواجهة الأمامية (`apps/web`):** **`tsc --noEmit` (`0 errors`)** + **`next build` (`Static Export` ناجح بحجم `14.4 kB`)**.
- **ما يتبقى مستقبلاً عند توفير خادم سحابي للـ `GPU` وقاعدة البيانات (`PHASE-7`):** تشغيل `PostgreSQL 16 + Redis 7 + FastAPI + SGLang/vLLM` على خادم سحابي وربط رابطه بخاصية `NEXT_PUBLIC_API_BASE_URL`، وتفعيل `Moyasar` أو `Tap` عند الرغبة بفتح الشحن المدفوع.
