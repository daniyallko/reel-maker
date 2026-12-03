import { StandaloneReel } from "@/components/html-reel";

export default async function ReelPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <StandaloneReel id={id} />;
}
