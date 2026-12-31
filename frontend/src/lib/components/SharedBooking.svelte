<script lang="ts">
  import { tick } from "svelte";
  import { app } from "$lib/app.svelte";
  import { clearedFor, type Confirming, missingIn, summaryOf, titleOf } from "$lib/booking-draft";
  import BookingFields from "$lib/components/BookingFields.svelte";
  import KindTile from "$lib/components/KindTile.svelte";
  import ReadingChoice from "$lib/components/ReadingChoice.svelte";
  import { Button } from "$lib/components/ui/button";
  import type { Kind } from "$lib/segment-form";
  import type { Segment } from "$lib/api-types";
  import { headline, nightsLabel } from "$lib/trips";
  import CircleCheck from "@lucide/svelte/icons/circle-check";

  type Props = {
    booking: Confirming; saving: boolean; prominent: boolean;
    onadd: (how: "ask" | "join" | "apart") => Promise<void>; onskip: () => Promise<void>; onundo: () => void; onswap: () => void;
  };
  let { booking: b = $bindable(), saving, prominent, onadd, onskip, onundo, onswap }: Props = $props();

  const KIND_WORD: Record<string, string> = { flight: "Flight", hotel: "Stay", car: "Car", train: "Train", cruise: "Cruise", parking: "Parking" };
  const UNNAMED = new Set(["Flight", "Hotel stay", "Car rental", "Train", "Cruise", "Parking"]);
  let box = $state<HTMLElement | null>(null);

  const d = $derived(b.draft);
  const title = $derived(titleOf(d));
  const missing = $derived(missingIn(d));
  const lacking = $derived(Object.keys(missing).length);
  const flagged = $derived(d.suggested || b.tried ? missing : {});
  const rows = $derived(summaryOf(d, app.state?.show_costs !== false));
  const about = $derived((d.kind === "flight" ? [d.provider.trim(), d.details.flight_number?.trim()].filter(Boolean).join(" ") : "") || (UNNAMED.has(title) ? "" : KIND_WORD[d.kind]));
  const nights = $derived(d.kind === "hotel" && d.start && d.end ? nightsLabel(d.start.slice(0, 10), d.end.slice(0, 10)) : "");
  const below = $derived([about, nights].filter(Boolean).join(" · "));
  const same = $derived(b.same);

  const focus = async (target: string) => { await tick(); box?.querySelector<HTMLElement>(target)?.focus(); };

  async function edit() {
    b.editing = true;
    await focus(lacking ? "[aria-invalid='true']" : "form select");
  }
  async function done() {
    b.editing = false;
    await focus("[data-edit]");
  }
  async function add(e?: SubmitEvent) {
    e?.preventDefault();
    b.tried = true;
    if (lacking) { await edit(); return; }
    await onadd("ask");
    if (b.state === "added") await focus("[data-open-trip]");
    else if (b.same) await focus("[data-same] button");
  }
  async function join(how: "join" | "apart") {
    await onadd(how);
    if (b.state === "added") await focus("[data-open-trip]");
  }
  async function skip() {
    await onskip();
    if (b.state === "skipped") await focus("[data-undo]");
  }
  async function undo() {
    onundo();
    await focus("[data-edit], [data-add]");
  }
  const kindChanged = (kind: string) => { if (!d.suggested && kind !== d.kind) Object.assign(b.draft, clearedFor(kind)); };
</script>

<li bind:this={box} class="rounded-booking bg-card px-4 text-card-foreground" data-testid="shared-booking" data-state={b.state}>
  <div class="flex min-h-16 items-center gap-3 py-2">
    <KindTile kind={d.kind as Kind} outline />
    <div class="flex min-w-0 flex-1 flex-col">
      <h2 class={`break-words text-[17px] font-bold ${b.state === "skipped" ? "text-muted-foreground" : ""}`}>{title}</h2>
      {#if b.state === "added"}<p class="flex items-center gap-1.5 text-sm text-status-ok-ink"><CircleCheck class="size-4 shrink-0" aria-hidden="true" />{b.joined ? "Filled in your booking" : "Added to your trips"}</p>
      {:else if b.state === "skipped"}<p class="text-sm text-muted-foreground">Skipped</p>
      {:else if below || Object.keys(flagged).length}<p class="text-sm text-muted-foreground">{below}{#if Object.keys(flagged).length}{below ? " · " : ""}<span class="font-semibold text-signal-ink">{lacking === 1 ? "1 detail missing" : `${lacking} details missing`}</span>{/if}</p>{/if}
    </div>
    {#if b.state === "added" && b.tripId !== null}<Button variant="outline" size="sm" href={`#trip/${b.tripId}`} aria-label={`Open trip: ${title}`} data-open-trip>Open trip</Button>
    {:else if b.state === "skipped"}<Button variant="outline" size="sm" disabled={saving} aria-label={`Undo skipping ${title}`} onclick={undo} data-undo>Undo</Button>{/if}
  </div>
  {#if b.state === "open"}
    <div class="h-px bg-border"></div>
    <div class="flex flex-col gap-4 py-4">
      {#if same}
        <div class="flex flex-col gap-3 rounded-xl border border-primary p-3" role="group" aria-label="This looks like a booking you already have" data-same>
          <p class="text-sm font-medium">This looks like a booking you already have</p>
          <p class="text-sm">{headline({ ...same, details: {} } as unknown as Segment)}{same.trip_name ? `, in ${same.trip_name}` : ""}</p>
          <p class="text-sm text-muted-foreground">It has the same confirmation code, around the same dates. You can fill in what that booking is missing instead of adding another. Nothing already there is changed.</p>
          <div class="flex flex-wrap gap-2">
            <Button disabled={saving} onclick={() => join("join")}>{saving ? "Adding…" : "Fill in that booking"}</Button>
            <Button variant="outline" disabled={saving} onclick={() => join("apart")}>Add as a separate booking</Button>
            <Button variant="ghost" disabled={saving} onclick={() => (b.same = null)}>Go back</Button>
          </div>
        </div>
      {:else if b.editing}
        <form class="flex flex-col gap-4" data-editor novalidate onsubmit={add} aria-label={d.suggested ? `Edit ${title}` : "Add a booking by hand"}>
          <BookingFields bind:draft={() => b.draft, (v) => (b.draft = { ...b.draft, ...v })} {saving} other={!!d.other} {onswap} onkind={kindChanged} missing={flagged} numbered />
          {@render problem()}
          <div class="flex flex-wrap gap-2">
            <Button type="submit" disabled={saving}>{saving ? "Adding…" : "Add to my trips"}</Button>
            {#if d.suggested}<Button variant="outline" disabled={saving} onclick={done}>Done</Button>{/if}
            <Button variant="ghost" disabled={saving} aria-label={d.suggested ? `Skip ${title}` : "Cancel this booking"} onclick={skip}>{d.suggested ? "Skip" : "Cancel"}</Button>
          </div>
        </form>
      {:else}
        {#if d.other}<ReadingChoice parsed={d.parsed} {saving} {onswap} />{/if}
        <dl class="grid grid-cols-[minmax(0,6.5rem)_minmax(0,1fr)] gap-x-4 gap-y-2.5" data-booking-rows>
          {#each rows as row (row.field)}
            <dt class="pt-0.5 text-sm text-muted-foreground">{row.label}</dt>
            <dd class="flex min-w-0 flex-col gap-0.5 text-base font-medium" data-row={row.field}>
              {#each row.lines as line, i (i)}<span class={`break-words ${row.field === "confirmation" ? "mono tracking-[0.04em]" : ""} ${i ? "text-sm font-normal text-muted-foreground" : ""}`}>{line}</span>{/each}
              {#if row.missing}<span class="flex flex-wrap items-center gap-x-2 gap-y-1"><span class="rounded-md bg-signal-soft px-2 py-0.5 text-sm font-semibold text-signal-ink">Missing</span>{#if row.note}<span class="text-sm font-normal text-muted-foreground">{row.note}</span>{/if}</span>
              {:else if row.note}<span class="text-sm font-normal leading-6 text-muted-foreground">{row.note}</span>{/if}
            </dd>
          {/each}
        </dl>
        {@render problem()}
        <div class="flex flex-wrap gap-2">
          {#if lacking}<Button disabled={saving} aria-label={`Fill in what’s missing: ${title}`} onclick={edit} data-edit>Fill in what’s missing</Button>
          {:else}
            <Button variant={prominent ? "default" : "outline"} disabled={saving} aria-label={`Add to my trips: ${title}`} onclick={() => add()} data-add>{saving && b.busy ? "Adding…" : "Add to my trips"}</Button>
            <Button variant="ghost" disabled={saving} aria-label={`Edit ${title}`} onclick={edit} data-edit>Edit</Button>
          {/if}
          <Button variant="ghost" disabled={saving} aria-label={`Skip ${title}`} onclick={skip}>Skip</Button>
        </div>
      {/if}
    </div>
  {/if}
</li>

{#snippet problem()}
  {#if b.error}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{b.error}</p>{/if}
{/snippet}
