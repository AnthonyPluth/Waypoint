<script lang="ts">
  import * as Card from "$lib/components/ui/card";
  import type { SavedCopy } from "$lib/offline";
  import { instant, untimed } from "$lib/trips";

  let { copy, segmentId, now = Date.now() }: { copy: SavedCopy; segmentId: number; now?: number } = $props();

  const departed = $derived.by(() => {
    const flight = copy.trip.segments.find((s) => s.id === segmentId);
    return !!flight && !untimed(flight) && instant(flight.start_local, flight.start_zone) <= now;
  });
  const found = $derived(departed ? null : (copy.lounges?.find((each) => each.segment_id === segmentId) ?? null));
</script>

{#if found}
  <Card.Root class="mb-6" data-testid="saved-lounges">
    <Card.Header>
      <Card.Title>Lounges at {found.iata}</Card.Title>
      <Card.Description>From the copy saved on this device{found.connection ? ", for your connection" : ""}.</Card.Description>
    </Card.Header>
    <Card.Content>
      <ul class="flex flex-col gap-1">
        {#each found.lounges as each (each.name + (each.terminal ?? ""))}
          <li class="break-words"><span class="font-medium">{each.name}</span>{#if each.terminal}<span class="text-muted-foreground"> · Terminal {each.terminal}</span>{/if}</li>
        {/each}
      </ul>
    </Card.Content>
  </Card.Root>
{/if}
