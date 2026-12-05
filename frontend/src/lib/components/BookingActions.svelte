<script lang="ts">
  import { errMsg } from "$lib/act";
  import type { Segment, StoredEmail } from "$lib/api-types";
  import { apiCall } from "$lib/contract";
  import DirectionsSheet from "$lib/components/DirectionsSheet.svelte";
  import GateCode from "$lib/components/GateCode.svelte";
  import MessageView from "$lib/components/MessageView.svelte";
  import { Button } from "$lib/components/ui/button";
  import { OptionsMenu, type OptionsMenuItem } from "$lib/components/ui/options-menu";
  import { changeItems, legName, type BookingActions } from "$lib/booking-menu";
  import { isMobile } from "$lib/platform";
  import { appWord, extraAddress, headline, untimed, vendorLink, type Card } from "$lib/trips";

  type Props = { card: Card; segment: Segment; now: number; links: boolean; canChange: boolean; changes: BookingActions; onchanged: () => Promise<void> | void; status?: boolean };
  let { card, segment: s, now, links, canChange, changes, onchanged, status = true }: Props = $props();

  const name = $derived(legName(card, s));
  const vendor = $derived(vendorLink(s, isMobile()));
  const open = $derived(links && !!s.links.app);
  const live = $derived(status && links && s.kind === "flight" && s.status !== "cancelled" && !untimed(s));
  const active = $derived(s.status !== "cancelled");
  const directions = $derived(links && active && s.links.directions);
  const call = $derived(links && active && s.links.call);
  const noAddress = $derived(links && (s.kind === "hotel" || s.kind === "cruise" || s.kind === "parking") && !s.details.address && active);
  const email = $derived(links && s.has_email);
  const address = $derived(active && links && ["hotel", "car", "cruise", "parking"].includes(s.kind) ? extraAddress(s)?.trim() : undefined);
  let mapping = $state(false);

  type Mail = { state: "loading" } | { state: "ready"; emails: StoredEmail[] } | { state: "error"; message: string };
  let mail = $state<Mail | undefined>(undefined);
  async function toggleMail() {
    if (mail) { mail = undefined; return; }
    mail = { state: "loading" };
    try {
      mail = { state: "ready", emails: (await apiCall<"GET /api/segments/{id}/emails">(`/api/segments/${s.id}/emails`)).emails };
    } catch (err) { mail = { state: "error", message: errMsg(err) }; }
  }

  const items = $derived<OptionsMenuItem[]>([
    ...(live ? [{ label: "Live status", href: `#trip/${s.trip_id}/flight/${s.id}` }] : []),
    ...(call ? [{ label: "Call", href: s.links.call as string }] : []),
    ...(address ? [{ label: "Directions in other apps", name: `Directions in other apps for ${name}`, onselect: () => { mapping = true; } }] : []),
    ...(email ? [{ label: mail ? "Hide email" : "View email", name: `${mail ? "Hide" : "View"} email for ${name}`, onselect: () => void toggleMail() }] : []),
    ...(canChange ? changeItems(card, s, changes) : []),
  ]);
  const primary = $derived(open || !!vendor || !!directions || noAddress);
</script>

{#if primary || items.length || (links && s.gate_code)}
  <div class="flex flex-wrap items-center gap-2" role="group" aria-label={`Actions for ${name}`} data-booking-actions-row>
    <GateCode segment={s} {now} onchanged={() => void onchanged()} />
    {#if open}<Button variant="outline" size="sm" href={s.links.app} target="_blank" rel="noopener noreferrer">{appWord(s, now, isMobile())}</Button>
    {:else if links && vendor}<Button variant="outline" size="sm" href={vendor.href}>{vendor.label}</Button>{/if}
    {#if directions}<Button variant="outline" size="sm" href={s.links.directions} target="_blank" rel="noopener noreferrer">Directions</Button>{/if}
    {#if noAddress && canChange}<Button variant="outline" size="sm" aria-label={`Add address to ${headline(s)}`} onclick={() => changes.onedit(s, "segment-address")}>Add address</Button>{/if}
    {#if items.length}
      <span class="ml-auto"><OptionsMenu iconOnly up align="right" label={`More options for ${name}`} text="More" {items} /></span>
    {/if}
  </div>
{/if}
{#if email && mail}
  <div class="flex flex-col gap-4" role="region" aria-label={`The email for ${name}`}>
    {#if mail.state === "loading"}<p class="text-sm text-muted-foreground" role="status">Opening the email…</p>
    {:else if mail.state === "error"}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{mail.message}</p>
    {:else if !mail.emails.length}<p class="text-sm text-muted-foreground">This email isn’t kept any more.</p>
    {:else}
      {#each mail.emails as e, i (i)}
        <div>
          {#if e.received || e.sender_domain}<p class="mb-1 text-sm text-muted-foreground">{[e.sender_domain, e.received && `sent ${e.received}`].filter(Boolean).join(" · ")}</p>{/if}
          <MessageView subject={e.subject} text={e.text} html={e.html} truncated={e.truncated} original={e.original} images={e.images} imagesAt={`/api/segments/${s.id}/emails/${i}/images/`} />
        </div>
      {/each}
    {/if}
  </div>
{/if}
{#if address}<DirectionsSheet {address} bind:open={mapping} />{/if}
