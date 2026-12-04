# فهرس الأدلة الجنائية والملفات والاختبارات (`AUDIT_EVIDENCE_INDEX.md`)

يربط هذا الفهرس كل حقيقة ونتيجة وردت في حزمة التدقيق الجنائي بالدليل المادي المباشر من ملفات المستودع أو مخرجات الفحص الفعلي المعزول.

---

## 1. أدلة اكتشاف المستودع وسجل `Git`

| معرّف الدليل | نوع الدليل | المصدر الدقيق | النتيجة المثبتة |
|---|---|---|---|
| **EVD-GIT-01** | حالة المستودع والالتزام الحالي | `git status --short --branch` & `git log -n 15` | الفرع `project_forensic_audit` عند الالتزام `65fd2cd` (مطابق لـ `main`) |
| **EVD-GIT-02** | انقسام الفروع غير المدمجة | `git branch -vv -a` & `git diff --stat` | وجود فرعين متوازيين كبيرين غير مدمجين: `dev/v3.7` (`184e9b5`, `221` ملفاً) و`comprehensive_project_audit` (`7cb34a9`, `163` ملفاً) |
| **EVD-GIT-03** | البحث عن مواصفات `JEBREX v1.3` | `git grep -i "JEBREX AI Specification\|quota_periods\|token_rotations" $(git rev-list --all)` | صفر نتائج (`0 matches`) في كامل تاريخ المستودع وجميع فروعه |

---

## 2. أدلة فحص الكود المصدري والإعدادات (`Static Forensic Inspection`)

| معرّف الدليل | الملف والأسطر | الحقيقة الجنائية المثبتة | المشاكل المرتبطة |
|---|---|---|---|
| **EVD-CODE-01** | [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L588-L595) | مسار التسجيل العام يمرر `role=str(body.get("role", "user"))` دون قيد | `FND-002` |
| **EVD-CODE-02** | [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L683-L703) | مسار غير موثق `/api/v1/code/run` يشغّل `subprocess.run([sys.executable, "-I", "-c", code_str])` | `FND-003` |
| **EVD-CODE-03** | [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L1757) | حقن `code` الخام داخل `innerHTML` لكتل `<svg>` بدون تعقيم | `FND-004` |
| **EVD-CODE-04** | [web_search.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/nourai/web_search.py#L318-L350) | استدعاء `urlopen(req)` على أي رابط في نص الرسالة دون حماية `SSRF` | `FND-005` |
| **EVD-CODE-05** | [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L2002) مقابل السطر `1619` | استدعاء `cleanAnswerFormat(out)` غير المعرّفة بدلاً من `cleanAnswerText(raw)` | `FND-006` |
| **EVD-CODE-06** | [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L149-L187) و`607, 619` | مصادقة `HMAC` مبسطة بلا OAuth/PKCE/RS256/Refresh/Revocation، وكوكي بلا `HttpOnly` أو `Secure` | `FND-007`, `FND-013` |
| **EVD-CODE-07** | [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L822-L913) و[production.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/deployment/production.py#L270-L278) | تجميع كامل قطع البث في قائمة وإرسالها كـ `application/json` دفعة واحدة | `FND-009` |
| **EVD-CODE-08** | [index.html](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/ui/index.html#L2078) و[web_search.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/nourai/web_search.py#L715) | إرسال المحادثات والذكريات ومقتطفات RAG إلى `https://text.pollinations.ai/openai` | `FND-010` |
| **EVD-CODE-09** | [engine.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/inference/engine.py#L122-L130) و`api/backend.py:750,803` | متغير `threading.Event` عالمي مشترك للإيقاف عبر جميع المستخدمين | `FND-011` |
| **EVD-CODE-10** | [production.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/deployment/production.py#L251-L261) و`api/backend.py:517,588-632` | عدم تمرير `client_ip`، وقراءة غير محدودة لـ `Content-Length`، وتجاوز `CORS` ببادئة `localhost` | `FND-014`, `FND-015`, `FND-017` |
| **EVD-CODE-11** | [backend.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/api/backend.py#L633-L641) و`781-791` | نسيان حذف مستندات RAG عند حذف الحساب، وتجاهل السجل والذاكرة وRAG وحارس الأمان في الوضع العصبي | `FND-016`, `FND-018` |
| **EVD-CODE-12** | [firebase-hosting-merge.yml](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/.github/workflows/firebase-hosting-merge.yml#L1-L16) و[Dockerfile](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/Dockerfile#L1-L9) | نشر حي بلا اختبارات، وحاوية تعمل بصلاحية `root` بدون `.dockerignore` | `FND-023`, `FND-024` |
| **EVD-CODE-13** | [engines.py](file:///C:/Users/info/.gemini/antigravity/worktrees/NourAI/project_forensic_audit/nourai/engines.py#L1-L268) | فحص الاستيراد عبر `git grep` أثبت أن `nourai.engines` غير مستوردة في أي ملف إنتاجي | `FND-032` |

---

## 3. أدلة التشغيل الفعلي المعزول والفحوص الحية في الذاكرة (`Dynamic Verification`)

| معرّف الدليل | نوع الفحص الحي | النتيجة المسجلة حرفياً |
|---|---|---|
| **EVD-RUN-01** | تشغيل `pytest -v` الكامل في نسخة معزولة (`scratch/isolated_test_run`) | `collected 262 items`: **`250 passed, 11 failed, 1 skipped in 45.18s`** (`PYTEST_EXIT_CODE=1`) |
| **EVD-RUN-02** | فحص بصمات `SHA256SUMS.txt` للإصدارات الثلاثة | `v1.0.0: 9/9`، `v1.1.0: 9/9`، **`v1.2.0: 6/9`** (اختلاف البصمة في `release_manifest.json` و`evaluation_report.json` و`nourai_v1_2_model.pt`) |
| **EVD-RUN-03** | فحص تكوين `checkpoints/v1_2/nourai_v1_2_model.pt` الفعلي وتجربة التوليد | `param_count: 4,871,168` (`d_model=256, n_layers=6`)؛ يهلوس `'صمة طر هي مدينة الدوحة، وه'` عند سؤاله عن فوائد النوم المبكر! |
| **EVD-RUN-04** | تجربة `PoC 1` في الذاكرة لتصعيد الصلاحيات | `POST /api/v1/users/register` مع `role="admin"` أعاد `201` ومكّن من قراءة `GET /api/v1/admin/users` (`200 OK`) |
| **EVD-RUN-05** | تجربة `PoC 2` في الذاكرة لحذف الحساب | بعد `DELETE /api/v1/users/me` (`200`)، ظل التوكن صالحاً وأعاد `GET /api/v1/documents` رمز `200` مع بقاء المستند المحفوظ (`remaining docs: 1`) |
| **EVD-RUN-06** | تجربة `PoC 3` في الذاكرة لحقن الأوامر بالوضع الافتراضي | `POST /api/v1/chat` لم يرفض حقن الأوامر وأعاد `200` من `neural_model` |
| **EVD-RUN-07** | تجربة `PoC 4` في الذاكرة لتخمين كلمات المرور | `10` محاولات خاطئة على `/api/v1/auth/token` مع حد `2/min` أعادت كلها `401` دون أي حظر `429` |
| **EVD-RUN-08** | تجربة `PoC 5` في الذاكرة لتجاوز قائمة حظر `/api/v1/code/run` | الكود `print(__import__('os').name, len(__import__('os').environ))` أعاد `200 OK` ونفذ على نظام التشغيل |
| **EVD-RUN-09** | فحص JavaScript في `ui/index.html` عبر `node --check` وعدّ المراجع | `cleanAnswerFormat` وردت مرة واحدة فقط (استدعاء بلا تعريف في السطر `2002`) مقابل `cleanAnswerText` (`3` مرات) |
