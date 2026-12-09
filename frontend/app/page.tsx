import { GlyphHome } from "@/components/glyph-home";
import { STUDIO_NAME } from "@/lib/branding";

export const metadata = { title: { absolute: STUDIO_NAME + " | HTML5 Game Studio" } };

export default function Home() {
  return <GlyphHome mode="game" />;
}
