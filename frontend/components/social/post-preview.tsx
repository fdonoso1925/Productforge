"use client";

import { Dialog } from "@base-ui/react/dialog";
import { Bookmark, ChevronLeft, ChevronRight, Globe2, Heart, MessageCircle, MoreHorizontal, Send, Share2, ThumbsUp, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { Fragment, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { captionsFor, type MediaUrls, NETWORKS, type Network, type SocialPostRow, type SocialStatus } from "@/lib/social";
import type { Market } from "@/lib/types";

// Nombre de la página y de la cuenta de Instagram: se piden una vez por visita e idioma.
const accountCache: Partial<Record<Market, Promise<SocialStatus | null>>> = {};
function accounts(market: Market): Promise<SocialStatus | null> {
  return (accountCache[market] ??= api.socialStatus(market).catch(() => null));
}

/** Texto con los #hashtags y los enlaces resaltados, como se ven en la red. */
function RichText({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\s+)/).map((part, i) =>
        /^#\w/u.test(part) ? (
          <span key={i} className="text-[#00376b] dark:text-[#e0f1ff]">
            {part}
          </span>
        ) : /^https?:\/\//.test(part) ? (
          <span key={i} className="text-[#385898] underline dark:text-[#4599ff]">
            {part}
          </span>
        ) : (
          <Fragment key={i}>{part}</Fragment>
        ),
      )}
    </>
  );
}

function Avatar({ name }: { name: string }) {
  return (
    <span className="grid size-8 shrink-0 place-items-center rounded-full bg-gradient-to-tr from-amber-400 via-pink-500 to-violet-600 p-[2px]">
      <span className="grid size-full place-items-center rounded-full bg-white text-xs font-bold text-neutral-800 uppercase">{name.slice(0, 1)}</span>
    </span>
  );
}

function Slides({ images, label }: { images: string[]; label: (n: number, total: number) => string }) {
  const [i, setI] = useState(0);
  const current = Math.min(i, images.length - 1);
  return (
    <div className="relative aspect-[4/5] w-full bg-neutral-200">
      {/* eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage */}
      <img src={images[current]} alt={label(current + 1, images.length)} className="size-full object-cover" />
      {images.length > 1 && (
        <>
          {current > 0 && (
            <button type="button" onClick={() => setI(current - 1)} aria-label="‹" className="absolute top-1/2 left-2 grid size-7 -translate-y-1/2 place-items-center rounded-full bg-white/85 text-neutral-800 shadow">
              <ChevronLeft className="size-4" aria-hidden />
            </button>
          )}
          {current < images.length - 1 && (
            <button type="button" onClick={() => setI(current + 1)} aria-label="›" className="absolute top-1/2 right-2 grid size-7 -translate-y-1/2 place-items-center rounded-full bg-white/85 text-neutral-800 shadow">
              <ChevronRight className="size-4" aria-hidden />
            </button>
          )}
          <span className="absolute top-3 right-3 rounded-full bg-black/60 px-2 py-0.5 text-[11px] text-white">
            {current + 1}/{images.length}
          </span>
          <span className="absolute -bottom-5 left-1/2 flex -translate-x-1/2 gap-1">
            {images.map((_, n) => (
              <span key={n} className={`size-1.5 rounded-full ${n === current ? "bg-[#0095f6]" : "bg-neutral-300"}`} />
            ))}
          </span>
        </>
      )}
    </div>
  );
}

function ReelVideo({ media }: { media: MediaUrls }) {
  return (
    <video
      src={media.video ?? undefined}
      poster={media.thumb ?? undefined}
      controls
      playsInline
      loop
      preload="metadata"
      className="absolute inset-0 size-full bg-black object-cover"
    />
  );
}

/** Cómo se verá en Instagram: feed (imagen o carrusel) o reel a pantalla completa. */
function InstagramMock({ post, media, name, caption }: { post: SocialPostRow; media: MediaUrls; name: string; caption: string }) {
  const t = useTranslations("social.preview");
  const [more, setMore] = useState(false);
  if (post.kind === "reel") {
    return (
      <div className="relative aspect-[9/16] w-full overflow-hidden bg-black text-white">
        <ReelVideo media={media} />
        <div className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col gap-1.5 bg-gradient-to-t from-black/75 to-transparent p-3 pr-12 pb-14">
          <span className="flex items-center gap-2 text-sm font-semibold">
            <Avatar name={name} />
            {name}
          </span>
          <p className="line-clamp-2 text-xs leading-snug">
            <RichText text={caption} />
          </p>
        </div>
        <div className="pointer-events-none absolute right-2 bottom-20 flex flex-col items-center gap-4">
          <Heart className="size-6" aria-hidden />
          <MessageCircle className="size-6" aria-hidden />
          <Send className="size-6" aria-hidden />
        </div>
      </div>
    );
  }
  return (
    <div className="bg-white text-neutral-900">
      <div className="flex items-center gap-2 px-3 py-2">
        <Avatar name={name} />
        <span className="text-sm font-semibold">{name}</span>
        <MoreHorizontal className="ml-auto size-5" aria-hidden />
      </div>
      <Slides images={media.images} label={(n, total) => t("slide", { n, total })} />
      <div className={`flex items-center gap-4 px-3 ${media.images.length > 1 ? "pt-7" : "pt-3"} pb-2`}>
        <Heart className="size-6" aria-hidden />
        <MessageCircle className="size-6" aria-hidden />
        <Send className="size-6" aria-hidden />
        <Bookmark className="ml-auto size-6" aria-hidden />
      </div>
      <p className={`px-3 pb-4 text-[13px] leading-snug whitespace-pre-line ${more ? "" : "line-clamp-3"}`}>
        <span className="mr-1 font-semibold">{name}</span>
        <RichText text={caption} />
      </p>
      {!more && caption.length > 140 && (
        <button type="button" onClick={() => setMore(true)} className="-mt-3 px-3 pb-3 text-[13px] text-neutral-500">
          {t("more")}
        </button>
      )}
    </div>
  );
}

/** Cómo se verá en la página de Facebook: el texto arriba y la foto, las fotos o el reel abajo. */
function FacebookMock({ post, media, name, caption }: { post: SocialPostRow; media: MediaUrls; name: string; caption: string }) {
  const t = useTranslations("social.preview");
  const [more, setMore] = useState(false);
  const images = media.images;
  return (
    <div className="bg-white text-neutral-900">
      <div className="flex items-center gap-2 px-3 pt-3">
        <span className="grid size-9 place-items-center rounded-full bg-[#1877f2] text-sm font-bold text-white uppercase">{name.slice(0, 1)}</span>
        <span className="flex flex-col leading-tight">
          <span className="text-sm font-semibold">{name}</span>
          <span className="flex items-center gap-1 text-xs text-neutral-500">
            {t("now")} · <Globe2 className="size-3" aria-hidden />
          </span>
        </span>
        <MoreHorizontal className="ml-auto size-5 text-neutral-500" aria-hidden />
      </div>
      <p className={`px-3 py-2 text-sm leading-snug whitespace-pre-line ${more ? "" : "line-clamp-4"}`}>
        <RichText text={caption} />
      </p>
      {!more && caption.length > 180 && (
        <button type="button" onClick={() => setMore(true)} className="-mt-2 px-3 pb-2 text-sm font-semibold text-neutral-500">
          {t("more")}
        </button>
      )}
      {post.kind === "reel" ? (
        <div className="relative aspect-[9/16] w-full bg-black">
          <ReelVideo media={media} />
        </div>
      ) : images.length === 1 ? (
        // eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage
        <img src={images[0]} alt={t("slide", { n: 1, total: 1 })} className="aspect-[4/5] w-full object-cover" />
      ) : (
        // Varias fotos en una publicación: Facebook las muestra en mosaico (la primera grande).
        <div className="grid grid-cols-2 gap-0.5">
          {images.slice(0, 4).map((src, n) => (
            <div key={src} className={`relative ${n === 0 && images.length !== 4 ? "col-span-2 aspect-[4/3]" : "aspect-square"}`}>
              {/* eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage */}
              <img src={src} alt={t("slide", { n: n + 1, total: images.length })} className="size-full object-cover" />
              {n === 3 && images.length > 4 && (
                <span className="absolute inset-0 grid place-items-center bg-black/50 text-2xl font-semibold text-white">+{images.length - 4}</span>
              )}
            </div>
          ))}
        </div>
      )}
      <div className="mx-3 flex justify-around border-t py-2 text-xs font-semibold text-neutral-500">
        <span className="flex items-center gap-1">
          <ThumbsUp className="size-4" aria-hidden />
          {t("like")}
        </span>
        <span className="flex items-center gap-1">
          <MessageCircle className="size-4" aria-hidden />
          {t("comment")}
        </span>
        <span className="flex items-center gap-1">
          <Share2 className="size-4" aria-hidden />
          {t("share")}
        </span>
      </div>
    </div>
  );
}

/** Vista previa a tamaño de teléfono, como se verá (o se ve) en Instagram y en Facebook, con el
 *  texto final de cada red (hashtags; en Facebook, el enlace de compra en las de venta). */
export function PostPreview({
  market,
  post,
  linkUrl,
  open,
  onOpenChange,
}: {
  market: Market;
  post: SocialPostRow;
  linkUrl: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("social.preview");
  const tn = useTranslations("social.networks");
  const chosen = NETWORKS.filter((n) => post.targets?.[n]);
  const [network, setNetwork] = useState<Network>(chosen[0] ?? "instagram");
  const [media, setMedia] = useState<MediaUrls | null>(null);
  const [status, setStatus] = useState<SocialStatus | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    void api
      .socialUrls(post.id)
      .then((m) => alive && setMedia(m))
      .catch(() => alive && setFailed(true));
    void accounts(market).then((s) => alive && setStatus(s));
    return () => {
      alive = false;
    };
  }, [open, post.id, market]);

  const captions = captionsFor(post, linkUrl);
  const name = network === "instagram" ? (status?.instagram ?? t("yourAccount")) : (status?.page ?? t("yourPage"));
  const published = post.published?.[network]?.id;

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-[80] bg-black/60 backdrop-blur-[2px] transition-opacity data-ending-style:opacity-0 data-starting-style:opacity-0" />
        <Dialog.Popup className="fixed top-1/2 left-1/2 z-[81] flex max-h-[calc(100dvh-2rem)] w-[min(400px,calc(100vw-1.5rem))] -translate-x-1/2 -translate-y-1/2 flex-col gap-3 overflow-y-auto rounded-2xl border bg-popover p-4 text-popover-foreground shadow-pop outline-none transition-[scale,opacity] data-ending-style:scale-[0.97] data-ending-style:opacity-0 data-starting-style:scale-[0.97] data-starting-style:opacity-0">
          <div className="flex items-center justify-between gap-2">
            <Dialog.Title className="font-heading text-base font-semibold">{t("title")}</Dialog.Title>
            <Dialog.Close className="grid size-8 place-items-center rounded-lg hover:bg-muted" aria-label={t("close")}>
              <X className="size-4" aria-hidden />
            </Dialog.Close>
          </div>
          <div className="flex gap-1 rounded-xl bg-muted p-1" role="tablist">
            {NETWORKS.map((n) => (
              <button
                key={n}
                type="button"
                role="tab"
                aria-selected={network === n}
                onClick={() => setNetwork(n)}
                className={`flex-1 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${network === n ? "bg-background shadow-sm" : "text-muted-foreground hover:text-foreground"}`}
              >
                {tn(n)}
                {!post.targets?.[n] && <span className="ml-1 text-xs text-muted-foreground">({t("notChosen")})</span>}
              </button>
            ))}
          </div>
          <Dialog.Description className="text-xs text-muted-foreground">
            {published ? t("published") : post.targets?.[network] ? t("willLook") : t("notChosenHint")}
          </Dialog.Description>
          <div className="mx-auto w-full max-w-[340px] overflow-hidden rounded-[28px] border-[6px] border-neutral-900 bg-white shadow-xl">
            {!media ? (
              <div className="grid aspect-[9/16] place-items-center text-sm text-neutral-500">{failed ? t("failed") : t("loading")}</div>
            ) : network === "instagram" ? (
              <InstagramMock post={post} media={media} name={name} caption={captions.instagram} />
            ) : (
              <FacebookMock post={post} media={media} name={name} caption={captions.facebook} />
            )}
          </div>
          {network === "instagram" && post.purpose === "sale" && linkUrl && <p className="text-xs text-muted-foreground">{t("instagramLink")}</p>}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
