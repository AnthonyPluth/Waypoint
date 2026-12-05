<script lang="ts">
  import RefreshCw from "@lucide/svelte/icons/refresh-cw";
  import { toast } from "svelte-sonner";
  import { act } from "$lib/act";
  import type { Segment } from "$lib/api-types";
  import { Button } from "$lib/components/ui/button";
  import { flightStatus, refreshFlightStatus, statusFor } from "$lib/flightstatus.svelte";
  import { endAt } from "$lib/trips";

  let { segment, class: klass = "" }: { segment: Segment; class?: string } = $props();
  let busy = $state(false);

  const list = $derived(flightStatus.list);
  const shown = $derived(list?.enabled === true && !list.paused && (!!statusFor(segment.id) || Date.now() <= endAt(segment) + 6 * 3_600_000));

  async function refresh() {
    const ok = await act(() => refreshFlightStatus(segment.id), { busy: (on) => (busy = on) });
    if (ok && !statusFor(segment.id) && !flightStatus.list?.paused) toast("No live status found for this flight yet.");
  }
</script>

{#if shown}
  <Button variant="ghost" size="icon" class={`size-11 text-muted-foreground ${klass}`} aria-label="Refresh live status" disabled={busy} onclick={refresh} data-live-refresh>
    <RefreshCw class={busy ? "animate-spin motion-reduce:animate-none" : ""} aria-hidden="true" />
  </Button>
{/if}
