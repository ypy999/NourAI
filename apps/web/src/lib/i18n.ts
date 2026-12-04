export type Locale = "ar" | "en" | "fr";

export interface Dictionary {
  dir: "rtl" | "ltr";
  brandSubtitle: string;
  freeModeBanner: string;
  newChat: string;
  conversations: string;
  noConversations: string;
  walletTitle: string;
  freeCreditsLabel: string;
  availableBalance: string;
  reservedBalance: string;
  welcomeGrantNote: string;
  deferredPaymentTitle: string;
  deferredPaymentDesc: string;
  redeemVoucherTitle: string;
  voucherPlaceholder: string;
  redeemBtn: string;
  ledgerTitle: string;
  noTransactions: string;
  adminVouchersTab: string;
  createVoucherBtn: string;
  revokeBtn: string;
  authTitle: string;
  registerTab: string;
  loginTab: string;
  verifyTab: string;
  emailLabel: string;
  passwordLabel: string;
  nameLabel: string;
  submitRegister: string;
  submitLogin: string;
  verifyBtn: string;
  logoutBtn: string;
  logoutAllBtn: string;
  composerPlaceholder: string;
  sendBtn: string;
  stopBtn: string;
  copyBtn: string;
  copiedBtn: string;
  liveApiBadge: string;
  previewSandboxBadge: string;
  settingsBtn: string;
  apiEndpointLabel: string;
  saveSettingsBtn: string;
  starterPrompts: { title: string; prompt: string }[];
}

export const DICTIONARIES: Record<Locale, Dictionary> = {
  ar: {
    dir: "rtl",
    brandSubtitle: "منصة الذكاء الاصطناعي المستقلة بنماذج خاصة ومحفظة رصيد مجانية",
    freeModeBanner: "مجاناً بالرصيد حالياً • 75.00 رصيد ترحيبي بعد توثيق البريد + قسائم شحن مجانية",
    newChat: "محادثة جديدة",
    conversations: "المحادثات",
    noConversations: "ابدأ محادثتك الأولى الآن",
    walletTitle: "محفظة الرصيد وسجل العمليات",
    freeCreditsLabel: "رصيد مجاني",
    availableBalance: "الرصيد المتاح",
    reservedBalance: "قيد الحجز المؤقت",
    welcomeGrantNote: "يُصرف الرصيد الترحيبي (75.00 كريدت ≈ 30 رسالة) تلقائياً لمرة واحدة فور توثيق البريد الإلكتروني.",
    deferredPaymentTitle: "الشحن الإلكتروني (قريباً)",
    deferredPaymentDesc: "المنصة متاحة حالياً مجاناً بنظام الرصيد الترحيبي وقسائم الشحن؛ سيتم تفعيل بوابات الدفع (Moyasar / Tap — مدى وApple Pay) لاحقاً دون المساس بمحفظتك.",
    redeemVoucherTitle: "شحن رصيد بقسيمة مجانية",
    voucherPlaceholder: "أدخل رمز القسيمة مثل JBX-FREE-2026-LAUNCH",
    redeemBtn: "استرداد القسيمة",
    ledgerTitle: "دفتر العمليات غير القابل للتعديل (BIGINT)",
    noTransactions: "لا توجد عمليات مسجلة بعد.",
    adminVouchersTab: "إدارة وإلغاء القسائم",
    createVoucherBtn: "إصدار قسيمة مجانية جديدة",
    revokeBtn: "إلغاء القسيمة",
    authTitle: "حسابك في JEBREX AI",
    registerTab: "إنشاء حساب مجاني",
    loginTab: "تسجيل الدخول",
    verifyTab: "توثيق البريد",
    emailLabel: "البريد الإلكتروني",
    passwordLabel: "كلمة المرور (12 حرفاً فأكثر)",
    nameLabel: "الاسم المعروض",
    submitRegister: "تسجيل وإرسال رمز التوثيق",
    submitLogin: "دخول",
    verifyBtn: "توثيق البريد واستلام 75.00 رصيد مجاني",
    logoutBtn: "خروج",
    logoutAllBtn: "خروج من كل الأجهزة",
    composerPlaceholder: "اكتب رسالتك إلى JEBREX AI... (Enter للإرسال، Shift+Enter لسطر جديد)",
    sendBtn: "إرسال",
    stopBtn: "إيقاف البث",
    copyBtn: "نسخ",
    copiedBtn: "تم النسخ",
    liveApiBadge: "متصل بخادم JEBREX API",
    previewSandboxBadge: "وضع التشغيل السحابي المستقل (مجاني بالرصيد)",
    settingsBtn: "إعدادات الاتصال",
    apiEndpointLabel: "رابط خادم FastAPI الخلفي (اختياري عند ربط خادم GPU)",
    saveSettingsBtn: "حفظ وإعادة الفحص",
    starterPrompts: [
      {
        title: "خطة معمارية لمشروع تقني",
        prompt: "صمم لي خطة تقنية مختصرة لإطلاق تطبيق سحابي يخدم 10,000 مستخدم يومياً بكفاءة عالية.",
      },
      {
        title: "مراجعة وتحسين كود برمجي",
        prompt: "اكتب دالة Python آمنة للتحقق من توقيع HMAC-SHA256 مع شرح الحماية ضد هجمات إعادة الإرسال.",
      },
      {
        title: "صياغة احترافية متعددة اللغات",
        prompt: "اكتب رسالة ترحيب رسمية بمستخدمي منصة JEBREX AI باللغتين العربية والإنجليزية.",
      },
    ],
  },
  en: {
    dir: "ltr",
    brandSubtitle: "Independent Self-Hosted AI Platform with Free-Credits Wallet",
    freeModeBanner: "Free-Credits Launch Mode • 75.00 Welcome Credits after email verification + Free Vouchers",
    newChat: "New Chat",
    conversations: "Conversations",
    noConversations: "Start your first conversation",
    walletTitle: "Credits Wallet & Immutable Ledger",
    freeCreditsLabel: "Free Credits",
    availableBalance: "Available Balance",
    reservedBalance: "Reserved in Stream",
    welcomeGrantNote: "Welcome grant (75.00 Credits ≈ 30 messages) is awarded atomically once after email verification.",
    deferredPaymentTitle: "Online Top-Up (Coming Soon)",
    deferredPaymentDesc: "JEBREX AI is currently running in Free-Credits & Vouchers mode. Payment gateways (Moyasar / Tap) will be enabled later with zero changes to your wallet.",
    redeemVoucherTitle: "Redeem Free Credit Voucher",
    voucherPlaceholder: "Enter voucher code e.g. JBX-FREE-2026-LAUNCH",
    redeemBtn: "Redeem",
    ledgerTitle: "Immutable Ledger (BIGINT micro_credits)",
    noTransactions: "No ledger entries yet.",
    adminVouchersTab: "Manage & Revoke Vouchers",
    createVoucherBtn: "Issue New Free Voucher",
    revokeBtn: "Revoke",
    authTitle: "JEBREX AI Account",
    registerTab: "Create Free Account",
    loginTab: "Sign In",
    verifyTab: "Verify Email",
    emailLabel: "Email Address",
    passwordLabel: "Password (12+ characters)",
    nameLabel: "Display Name",
    submitRegister: "Register & Send Verification",
    submitLogin: "Sign In",
    verifyBtn: "Verify Email & Claim 75.00 Free Credits",
    logoutBtn: "Sign Out",
    logoutAllBtn: "Sign Out All Devices",
    composerPlaceholder: "Ask JEBREX AI... (Enter to send, Shift+Enter for newline)",
    sendBtn: "Send",
    stopBtn: "Stop",
    copyBtn: "Copy",
    copiedBtn: "Copied",
    liveApiBadge: "Connected to JEBREX API",
    previewSandboxBadge: "Cloud Standalone Mode (Free Credits)",
    settingsBtn: "Connection Settings",
    apiEndpointLabel: "FastAPI Control Plane URL (optional when attaching GPU backend)",
    saveSettingsBtn: "Save & Re-check",
    starterPrompts: [
      {
        title: "System Architecture Blueprint",
        prompt: "Design a concise production architecture to serve 10,000 daily visitors with strict credit accounting.",
      },
      {
        title: "Secure Code Implementation",
        prompt: "Write a clean Python HMAC-SHA256 request verifier with timestamp skew and nonce replay protection.",
      },
      {
        title: "Bilingual Executive Summary",
        prompt: "Write an executive product announcement for JEBREX AI in English and Arabic.",
      },
    ],
  },
  fr: {
    dir: "ltr",
    brandSubtitle: "Plateforme IA Indépendante Auto-Hébergée avec Portefeuille de Crédits Gratuits",
    freeModeBanner: "Mode Crédits Gratuits • 75.00 crédits de bienvenue après vérification e-mail + Bons gratuits",
    newChat: "Nouvelle discussion",
    conversations: "Discussions",
    noConversations: "Démarrez votre première discussion",
    walletTitle: "Portefeuille & Grand Livre Immuable",
    freeCreditsLabel: "Crédits Gratuits",
    availableBalance: "Solde disponible",
    reservedBalance: "Réservé en cours",
    welcomeGrantNote: "L'allocation de bienvenue (75.00 crédits ≈ 30 messages) est accordée une seule fois après vérification de l'e-mail.",
    deferredPaymentTitle: "Paiement en ligne (Bientôt)",
    deferredPaymentDesc: "La plateforme fonctionne actuellement gratuitement avec crédits et bons d'achat ; le paiement sera activé ultérieurement.",
    redeemVoucherTitle: "Utiliser un bon gratuit",
    voucherPlaceholder: "Code du bon ex. JBX-FREE-2026-LAUNCH",
    redeemBtn: "Activer",
    ledgerTitle: "Grand Livre Immuable (BIGINT)",
    noTransactions: "Aucune transaction enregistrée.",
    adminVouchersTab: "Gérer & Révoquer les Bons",
    createVoucherBtn: "Créer un bon gratuit",
    revokeBtn: "Révoquer",
    authTitle: "Compte JEBREX AI",
    registerTab: "Créer un compte",
    loginTab: "Connexion",
    verifyTab: "Vérifier l'e-mail",
    emailLabel: "Adresse e-mail",
    passwordLabel: "Mot de passe (12+ caractères)",
    nameLabel: "Nom affiché",
    submitRegister: "S'inscrire",
    submitLogin: "Se connecter",
    verifyBtn: "Vérifier et recevoir 75.00 crédits gratuits",
    logoutBtn: "Déconnexion",
    logoutAllBtn: "Déconnecter tous les appareils",
    composerPlaceholder: "Posez votre question à JEBREX AI...",
    sendBtn: "Envoyer",
    stopBtn: "Arrêter",
    copyBtn: "Copier",
    copiedBtn: "Copié",
    liveApiBadge: "Connecté à JEBREX API",
    previewSandboxBadge: "Mode Cloud Autonome (Crédits Gratuits)",
    settingsBtn: "Paramètres réseau",
    apiEndpointLabel: "URL du serveur FastAPI (optionnel)",
    saveSettingsBtn: "Enregistrer",
    starterPrompts: [
      {
        title: "Architecture distribuée",
        prompt: "Explique comment concevoir un grand livre financier immuable en PostgreSQL 16 pour une plateforme IA.",
      },
      {
        title: "Sécurité des sessions",
        prompt: "Pourquoi les cookies __Host- HttpOnly avec protection CSRF liée à la session sont-ils supérieurs au localStorage ?",
      },
      {
        title: "Rédaction multilingue",
        prompt: "Rédige un message de bienvenue professionnel pour JEBREX AI en français et en arabe.",
      },
    ],
  },
};
