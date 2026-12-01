import type { Metadata } from "next";
import { Atkinson_Hyperlegible, Barlow_Semi_Condensed } from "next/font/google";
import "./globals.css";

const display = Barlow_Semi_Condensed({
  variable: "--nf-display",
  subsets: ["latin", "latin-ext"],
  weight: ["500", "600", "700"],
});

const body = Atkinson_Hyperlegible({
  variable: "--nf-body",
  subsets: ["latin", "latin-ext"],
  weight: ["400", "700"],
});

export const metadata: Metadata = {
  title: "AP Exception Desk",
  description: "E-invoice exceptions: EN 16931 checks, PO matching, human-approved supplier drafts, EXTF export.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className={`${display.variable} ${body.variable}`}>{children}</body>
    </html>
  );
}
