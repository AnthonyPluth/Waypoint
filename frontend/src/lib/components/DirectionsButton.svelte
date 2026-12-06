<script lang="ts">
  import DirectionsSheet from "$lib/components/DirectionsSheet.svelte";
  import { Button } from "$lib/components/ui/button";
  import type { ComponentProps } from "svelte";

  // `url` is the booking's directions link (links.directions); its `query` is the place to head for. The button opens the
  // sheet of map apps for that place; a link with no place in it stays a plain link.
  let { url, variant = "outline", size }: { url: string; variant?: ComponentProps<typeof Button>["variant"]; size?: ComponentProps<typeof Button>["size"] } = $props();
  let open = $state(false);
  const place = $derived.by(() => {
    try { return new URL(url).searchParams.get("query")?.trim() ?? ""; } catch { return ""; }
  });
</script>

{#if place}
  <Button {variant} {size} aria-haspopup="dialog" onclick={() => (open = true)}>Directions</Button>
  <DirectionsSheet address={place} bind:open />
{:else}
  <Button {variant} {size} href={url} target="_blank" rel="noopener noreferrer">Directions</Button>
{/if}
