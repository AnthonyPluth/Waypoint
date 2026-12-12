<script lang="ts">
  import type { Segment } from "$lib/api-types";
  import type { CodeMoment } from "$lib/gate-code";
  import DayTime from "$lib/components/DayTime.svelte";
  import GateCode from "$lib/components/GateCode.svelte";
  import KindTile from "$lib/components/KindTile.svelte";
  import { Button } from "$lib/components/ui/button";
  import { headline } from "$lib/trips";
  import QrCode from "@lucide/svelte/icons/qr-code";

  type Props = { segment: Segment; moment: CodeMoment; now: number };
  let { segment, moment, now }: Props = $props();

  let showing = $state(false);
  let button = $state<HTMLElement | null>(null);
  const lot = $derived(headline(segment));
</script>

<section class="mb-4 flex flex-col gap-3 rounded-[18px] border border-border p-4 shadow-sm" aria-label={`Parking code for ${lot}`} data-testid="code-now"
  style="background: linear-gradient(165deg, color-mix(in oklab, var(--kind-parking) 18%, var(--card)) 0%, var(--card) 72%)">
  <div class="flex items-start gap-3">
    <KindTile kind="parking" decorative />
    <div class="min-w-0 flex-1">
      <p class="eyebrow">{moment === "entry" ? "Parking entry" : "Parking exit"}</p>
      <p class="break-words text-[17px] font-semibold">{lot}</p>
      <p class="text-caption text-muted-foreground" data-testid="code-now-time">{moment === "entry" ? "Entry" : "Exit"} <DayTime {segment} end={moment === "exit"} dated /></p>
    </div>
  </div>
  <Button bind:ref={button} size="lg" class="w-full" aria-label={`Show QR code for ${lot}`} onclick={() => (showing = true)}><QrCode aria-hidden="true" />Show QR code</Button>
</section>
<GateCode {segment} {now} buttons={false} readOnly bind:showing={() => showing, (v) => { showing = v; if (!v) button?.focus(); }} />
