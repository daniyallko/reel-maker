import { GlyphHome } from "@/components/glyph-home";
import { STUDIO_NAME } from "@/lib/branding";

export const metadata = { title: { absolute: STUDIO_NAME + " | 2D Game Studio" } };

export default function Home() {
  return <GlyphHome mode="game" />;
}
