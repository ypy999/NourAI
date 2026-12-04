import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "JEBREX AI — منصة الذكاء الاصطناعي المستقلة",
  description:
    "منصة ذكاء اصطناعي مستقلة تدعم العربية والإنجليزية والفرنسية بنماذج خاصة ونظام رصيد مجاني دقيق.",
  manifest: "/manifest.json",
  icons: {
    icon: "/icon.svg",
    apple: "/icon.svg",
  },
  verification: {
    google: ["googleba5e2e501ed82fe6", "d1hgHSrz7rNQO4_8yL8cb1md45P1GtW2ekbQQY0xELc"],
  },
  openGraph: {
    type: "website",
    title: "JEBREX AI — منصة الذكاء الاصطناعي المستقلة",
    description:
      "محادثات ذكاء اصطناعي متعددة اللغات بنماذج خاصة ومحفظة رصيد مجاني ترحيبي وقسائم شحن.",
    url: "https://ypyai-95ca7.web.app/",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#090d16",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ar" dir="rtl" className="dark" suppressHydrationWarning>
      <body className="bg-slate-950 text-slate-100 antialiased selection:bg-emerald-500/30">
        {children}
      </body>
    </html>
  );
}
