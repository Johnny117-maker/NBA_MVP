import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Geist, Geist_Mono } from "next/font/google";

import { Sidebar } from "@/components/sidebar";
import "./globals.css";

const geistSans = Geist({ variable: "--font-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "NBA Analytics Lab", template: "%s · NBA Analytics Lab" },
  description: "Projeções, probabilidades calibradas e valor esperado para a NBA.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="pt-BR" className={`dark ${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="min-h-full bg-background text-foreground lg:flex">
        <Sidebar />
        <main className="mx-auto w-full max-w-7xl flex-1 space-y-8 px-4 py-6 md:px-8 md:py-8">{children}</main>
      </body>
    </html>
  );
}
