"use client";

import { Clapperboard, GalleryHorizontal, Image as ImageIcon, Minus, Plus, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { ConfirmButton } from "@/components/product/confirm-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox, Loading } from "@/components/wizard/step-nav";
import { Link, useRouter } from "@/i18n/navigation";
import { ApiError, api } from "@/lib/api";
import { countsError, isHttpsUrl, KINDS, MAX_PER_KIND, MAX_TOTAL, type PostKind } from "@/lib/social";
import { createClient } from "@/lib/supabase/client";
import type { Market } from "@/lib/types";
import { SocialStatusCard } from "./social-status";

const SELECT_CLASS = "h-11 w-full min-w-0 rounded-xl border border-border bg-card px-3 text-sm font-semibold";
const ICONS = { image: ImageIcon, carousel: GalleryHorizontal, reel: Clapperboard } as const;

type ProductOption = { id: string; niche: string; market: Market; outline: { product_name?: string } | null };

function message(e: unknown): string {
  if (e instanceof ApiError) return e.errors.length ? e.errors.join(" · ") : e.message;
  return e instanceof Error ? e.message : String(e);
}

/** Pedir publicaciones de un producto: cuántas de cada tipo y el enlace de compra. */
export function SocialWizard({ productId }: { productId?: string }) {
  const t = useTranslations("social.wizard");
  const tk = useTranslations("social");
  const tc = useTranslations("common");
  const tm = useTranslations("markets");
  const router = useRouter();
  const [products, setProducts] = useState<ProductOption[] | null>(null);
  const [product, setProduct] = useState(productId ?? "");
  const [counts, setCounts] = useState<Record<PostKind, number>>({ image: 3, carousel: 2, reel: 1 });
  const [link, setLink] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    let alive = true;
    void createClient()
      .from("products")
      .select("id, niche, market, outline")
      .eq("status", "ready")
      .order("created_at", { ascending: false })
      .limit(100)
      .then(({ data, error: failure }) => {
        if (!alive) return;
        if (failure) setError(failure.message);
        else setProducts((data ?? []) as ProductOption[]);
      });
    return () => {
      alive = false;
    };
  }, []);

  const market = products?.find((p) => p.id === product)?.market;
  const total = KINDS.reduce((sum, k) => sum + counts[k], 0);
  const problem = countsError(counts);
  const linkOk = !link.trim() || isHttpsUrl(link);
  const ready = Boolean(product) && !problem && linkOk && !pending;

  const bump = (kind: PostKind, delta: number) =>
    setCounts((c) => ({ ...c, [kind]: Math.max(0, Math.min(MAX_PER_KIND, c[kind] + delta)) }));

  const submit = async () => {
    setPending(true);
    setError(null);
    try {
      const { set_id } = await api.socialCreate({
        product_id: product,
        ...counts,
        ...(link.trim() ? { link_url: link.trim() } : {}),
      });
      router.push(`/social/${set_id}`);
    } catch (e) {
      setError(message(e));
      setPending(false);
    }
  };

  return (
    <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-6 px-5 py-7 md:px-10 md:py-10">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("title")}</h1>
          <p className="text-sm text-muted-foreground">{t("hint")}</p>
        </div>
        <Link href="/social" className="text-sm text-muted-foreground hover:underline">
          {t("back")}
        </Link>
      </header>

      {market && <SocialStatusCard key={market} market={market} />}

      <section className="flex flex-col gap-3 rounded-xl border p-4">
        <h2 className="font-semibold">{t("productTitle")}</h2>
        {!products && !error && <Loading text={tc("loading")} />}
        {products && products.length === 0 && <p className="text-sm text-muted-foreground">{t("noProducts")}</p>}
        {products && products.length > 0 && (
          <div className="flex flex-col gap-1">
            <Label htmlFor="sw-product">{t("productLabel")}</Label>
            <select id="sw-product" value={product} onChange={(e) => setProduct(e.target.value)} className={SELECT_CLASS}>
              <option value="">{t("productPick")}</option>
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.outline?.product_name ?? p.niche} · {tm(p.market)}
                </option>
              ))}
            </select>
            <p className="text-xs text-muted-foreground">{t("productHint")}</p>
          </div>
        )}
      </section>

      <section className="flex flex-col gap-4 rounded-xl border p-4">
        <div>
          <h2 className="font-semibold">{t("countsTitle")}</h2>
          <p className="text-sm text-muted-foreground">{t("countsHint")}</p>
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          {KINDS.map((kind) => {
            const Icon = ICONS[kind];
            return (
              <div key={kind} className="flex flex-col gap-3 rounded-xl border bg-card p-3">
                <span className="flex items-center gap-2 font-medium">
                  <Icon className="size-4 text-brand" aria-hidden />
                  {tk(`kinds.${kind}`)}
                </span>
                <span className="text-xs text-muted-foreground">{t(`kindHint.${kind}`)}</span>
                <div className="flex items-center justify-between gap-2">
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label={t("less", { kind: tk(`kinds.${kind}`) })}
                    onClick={() => bump(kind, -1)}
                    disabled={counts[kind] === 0}
                  >
                    <Minus aria-hidden />
                  </Button>
                  <span className="text-2xl font-semibold tabular-nums" aria-live="polite">
                    {counts[kind]}
                  </span>
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label={t("more", { kind: tk(`kinds.${kind}`) })}
                    onClick={() => bump(kind, 1)}
                    disabled={counts[kind] >= MAX_PER_KIND}
                  >
                    <Plus aria-hidden />
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
        <p className={`text-xs ${problem ? "text-destructive" : "text-muted-foreground"}`}>
          {problem === "none" ? t("countsNone") : problem === "tooMany" ? t("countsTooMany", { max: MAX_TOTAL }) : t("countsTotal", { total })}
        </p>
        <p className="text-xs text-muted-foreground">{t("mix")}</p>
      </section>

      <section className="flex flex-col gap-2 rounded-xl border p-4">
        <Label htmlFor="sw-link">{t("link")}</Label>
        <Input id="sw-link" type="url" inputMode="url" placeholder="https://" value={link} onChange={(e) => setLink(e.target.value)} />
        <p className={`text-xs ${linkOk ? "text-muted-foreground" : "text-destructive"}`}>{linkOk ? t("linkHint") : t("linkInvalid")}</p>
      </section>

      {error && <ErrorBox message={error} />}
      <div className="flex flex-wrap items-center gap-3">
        <ConfirmButton
          size="default"
          label={t("create")}
          confirmLabel={t("confirm")}
          onConfirm={() => void submit()}
          disabled={!ready}
          icon={<Sparkles aria-hidden />}
        />
        <p className={`text-xs ${!product ? "text-warning" : "text-muted-foreground"}`}>
          {pending ? t("creating") : !product ? t("pickFirst") : t("createHint")}
        </p>
      </div>
    </main>
  );
}
