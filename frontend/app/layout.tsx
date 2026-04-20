import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ASME \u2014 Solana Meme Coin Trading Bot",
  description: "Real-time Solana token discovery, Jupiter swap execution, auto-trading & risk management",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-background text-foreground antialiased">
        {children}
      </body>
    </html>
  );
}
