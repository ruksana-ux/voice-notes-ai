import { SharePortal } from "@/components/share/share-portal";

export const dynamic = "force-dynamic";

export default async function SharePage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  return <SharePortal token={token} />;
}
