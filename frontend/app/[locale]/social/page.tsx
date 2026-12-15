import { setRequestLocale } from "next-intl/server";
import { SocialList } from "@/components/social/social-list";

export default async function SocialPage({ params }: PageProps<"/[locale]/social">) {
  const { locale } = await params;
  setRequestLocale(locale);
  return <SocialList />;
}
