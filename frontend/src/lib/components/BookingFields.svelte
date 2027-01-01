<script lang="ts">
  import { type BookingDraft, detailLabel, endLabel, KINDS, placeLabels, SHOWN, startLabel } from "$lib/booking-draft";
  import FlightLength from "$lib/components/FlightLength.svelte";
  import ReadingChoice from "$lib/components/ReadingChoice.svelte";
  import ZoneSelect from "$lib/components/ZoneSelect.svelte";
  import { Input } from "$lib/components/ui/input";
  import { amountChars } from "$lib/money";
  import { SAME_AS_PICKUP, SEAT_LIMIT } from "$lib/segment-form";

  type Props = { draft: BookingDraft; saving: boolean; other: boolean; onswap: () => void; onkind: (kind: string) => void; missing?: Record<string, string>; numbered?: boolean };
  let { draft: d = $bindable(), saving, other, onswap, onkind, missing = {}, numbered = false }: Props = $props();

  const uid = $props.id();
  const labels = $derived(placeLabels(d.kind));
  const selectClass = "border-input bg-secondary w-full rounded-xl border px-3 py-2 text-base outline-none focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] md:text-sm";
  const aria = (field: string) => (missing[field] ? { "aria-invalid": "true" as const, "aria-describedby": `${uid}-${field}` } : {});
</script>

{#snippet lacks(field: string)}
  {#if missing[field]}<span id={`${uid}-${field}`} class="text-sm text-signal-ink" data-missing={field}>{missing[field]}</span>{/if}
{/snippet}

{#snippet detailField(key: string)}
  {@const outlined = !!d.sources[key] || d.read.includes(key)}
  <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">{detailLabel(d.kind, key)} {#if d.sources[key]}<span class="font-normal text-muted-foreground">from “{d.sources[key]}”</span>{/if}</span>
    <Input class={outlined ? "ring-2 ring-primary" : ""} value={d.details[key] ?? ""} oninput={(e) => (d.details[key] = e.currentTarget.value)} maxlength={key === "address" ? 300 : 200} autocomplete="off" {...aria(key)} />{@render lacks(key)}</label>
{/snippet}

{#if other}<ReadingChoice parsed={d.parsed} {saving} {onswap} />{/if}
<label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">What is it?</span>
  <select value={d.kind} onchange={(e) => { onkind(e.currentTarget.value); d.kind = e.currentTarget.value; }} class={selectClass}>{#each KINDS as [key, name] (key)}<option value={key}>{name}</option>{/each}</select></label>
<label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Provider</span>
  <Input bind:value={d.provider} maxlength={100} autocomplete="off" /></label>
<label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Confirmation code {#if d.sources["confirmation"]}<span class="font-normal text-muted-foreground">from “{d.sources["confirmation"]}”</span>{/if}</span>
  <Input class={d.sources["confirmation"] ? "ring-2 ring-primary" : ""} bind:value={d.confirmation} maxlength={50} autocomplete="off" spellcheck={false} /></label>
<label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">{labels[0]} {#if d.sources["origin"]}<span class="font-normal text-muted-foreground">from “{d.sources["origin"]}”</span>{/if}</span>
  <Input class={d.sources["origin"] ? "ring-2 ring-primary" : ""} bind:value={d.origin} required maxlength={100} autocomplete="off" {...aria("origin")} />{@render lacks("origin")}</label>
{#if labels[1]}
  <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">{labels[1]}</span>
    <Input bind:value={d.destination} required={d.kind === "flight"} maxlength={100} autocomplete="off" placeholder={d.kind === "car" ? SAME_AS_PICKUP : ""} {...aria("destination")} />{@render lacks("destination")}</label>
{/if}
<label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">{startLabel(d.kind)} {#if d.sources["start_local"]}<span class="font-normal text-muted-foreground">from “{d.sources["start_local"]}”</span>{/if}</span>
  <Input type="datetime-local" class={d.sources["start_local"] ? "ring-2 ring-primary" : ""} bind:value={d.start} required {...aria("start")} />{@render lacks("start")}</label>
<label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">{endLabel(d.kind)} {#if d.sources["end_local"]}<span class="font-normal text-muted-foreground">from “{d.sources["end_local"]}”</span>{/if}</span>
  <Input type="datetime-local" class={d.sources["end_local"] ? "ring-2 ring-primary" : ""} bind:value={d.end} required {...aria("end")} />{@render lacks("end")}</label>
{#if d.kind === "flight"}<FlightLength origin={d.origin} destination={d.destination} start={d.start} end={d.end} />{/if}
<div class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Cost</span>
  <div class="flex gap-3">
    <Input class={`min-w-0 flex-1 ${d.cost ? "ring-2 ring-primary" : ""}`} bind:value={d.cost} oninput={(e) => { const clean = amountChars(e.currentTarget.value); if (clean !== e.currentTarget.value) e.currentTarget.value = clean; d.cost = clean; }} inputmode="decimal" autocomplete="off" spellcheck={false} placeholder="1,240.00" aria-label="Cost amount" />
    <Input class="w-24 uppercase" bind:value={d.currency} maxlength={3} autocomplete="off" spellcheck={false} placeholder="USD" aria-label="Cost currency" />
  </div></div>
{#if d.kind === "hotel" || d.kind === "parking"}
  {@render detailField("address")}
  <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Time zone</span>
    <ZoneSelect bind:value={d.startZone} blank="Work it out from the address" /></label>
  {@render detailField("phone")}
{:else if d.kind !== "flight"}
  <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Time zone where it starts</span>
    <ZoneSelect bind:value={d.startZone} blank={d.kind === "cruise" ? "Choose a time zone" : "Work it out from the airport"} required={d.kind === "cruise"} invalid={!!missing["startZone"]} describedby={missing["startZone"] ? `${uid}-startZone` : undefined} />{@render lacks("startZone")}</label>
  <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Time zone where it ends</span>
    <ZoneSelect bind:value={d.endZone} blank="Same as where it starts" /></label>
  {#if d.kind === "car" && d.addressField}
    <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Pick-up address</span>
      <Input value={d.details["address"] ?? ""} oninput={(e) => (d.details["address"] = e.currentTarget.value)} maxlength={300} autocomplete="off" /></label>
  {/if}
  {#each SHOWN[d.kind] ?? [] as key (key)}{@render detailField(key)}{/each}
{:else}
  {#each SHOWN.flight as key (key)}{#if d.read.includes(key) || (numbered && key === "flight_number")}{@render detailField(key)}{/if}{/each}
  {#if d.travelers.length}
    <div class="flex flex-col gap-1.5 text-sm" role="group" aria-label="Seats"><span class="font-medium">Seats <span class="font-normal text-muted-foreground">as the email prints them</span></span>
      {#each d.travelers as t (t.name)}
        <label class="flex items-center gap-3"><span class="min-w-0 flex-1 break-words">{t.name}</span>
          <Input class="w-24 ring-2 ring-primary" bind:value={t.seat} maxlength={SEAT_LIMIT} autocomplete="off" spellcheck={false} aria-label={`Seat for ${t.name}`} /></label>
      {/each}
    </div>
  {/if}
{/if}
