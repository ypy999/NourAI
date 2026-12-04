# المساعد العربي المحلي (`assistant_v2`)

مشروع مستقل بالكامل داخل `D:\NourAI\assistant_v2\` لبناء مساعد ذكاء اصطناعي عربي يعمل محلياً على المعالج المركزي (`Intel Core i3`، رام `7.9 GB`، بدون بطاقة رسومية `GPU`) بأسلوب إجابة مباشر ومنظم وصادق عند عدم المعرفة مع دعم البحث والمصادر.

---

## هيكل المجلد الحالي (نهاية المرحلة الأولى)

```text
D:\NourAI\assistant_v2\
├── LICENSES.md                        # سجل التراخيص المُتحقق منها (Apache-2.0 للنماذج، MIT لـ llama.cpp)
├── REPORT.md                          # التقرير الهندسي ونتائج المقارنة والتقييم اللغوي
├── README.md                          # دليل الإعداد والتشغيل
├── pyproject.toml                     # إعدادات الحزمة والاختبارات
├── bin/llama_cpp/                     # محرك llama.cpp الرسمي (llama-server.exe / llama-cli.exe)
├── models/                            # ملفات النماذج بصيغة GGUF (Q4_K_M) وبيان بصمات SHA-256
├── benchmarks/
│   ├── arabic_30_questions.json       # مجموعة الـ 30 سؤالاً عربياً المتنوعة
│   ├── stage1_results.json            # الإجابات الكاملة والقياسات الفعلية للنماذج الثلاثة
│   └── stage1_comparison_table.md     # جدول المقارنة الملخص
├── scripts/
│   ├── download_stage1_assets.py      # تنزيل llama.cpp والنماذج الثلاثة مع التحقق من SHA-256
│   └── run_stage1_benchmark.py        # قياس السرعة والرام وتقييم الـ 30 سؤالاً
├── src/assistant_v2/
│   ├── llama_runner.py                # مشغّل خادم llama-server وعداد الذاكرة والسرعة
│   └── evaluator_stage1.py            # مقيّم الإجابات العربية وكشف الهلوسة وتسرب اللغات
└── tests/
    └── test_stage1_models.py          # اختبارات المرحلة الأولى (pytest)
```

---

## خطوات التشغيل (المرحلة الأولى)

```powershell
# 1. تنزيل المحرك والنماذج الثلاثة (مع الاستئناف التلقائي وحساب SHA-256)
D:\NourAI\assistant_v2\.venv\Scripts\python.exe D:\NourAI\assistant_v2\scripts\download_stage1_assets.py

# 2. تشغيل التقييم الكامل (30 سؤالاً عربياً × 3 نماذج) على المعالج
D:\NourAI\assistant_v2\.venv\Scripts\python.exe D:\NourAI\assistant_v2\scripts\run_stage1_benchmark.py

# 3. تشغيل الاختبارات الآلية للمرحلة الأولى
D:\NourAI\assistant_v2\.venv\Scripts\python.exe -m pytest -c D:\NourAI\assistant_v2\pyproject.toml D:\NourAI\assistant_v2\tests -v
```
