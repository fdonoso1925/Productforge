import { setRequestLocale } from "next-intl/server";
import { SetView } from "@/components/social/set-view";

export default async function SocialSetPage({ params }: PageProps<"/[locale]/social/[id]">) {
  const { locale, id } = await params;
  setRequestLocale(locale);
  return <SetView setId={id} />;
}
