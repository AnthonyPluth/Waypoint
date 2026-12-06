<script lang="ts">
  import DirectionsSheet from "$lib/components/DirectionsSheet.svelte";
  import { Button } from "$lib/components/ui/button";
  import { toast } from "svelte-sonner";
  import type { ComponentProps } from "svelte";

  let { url, variant = "outline", size }: { url: string; variant?: ComponentProps<typeof Button>["variant"]; size?: ComponentProps<typeof Button>["size"] } = $props();
  let open = $state(false);
  const place = $derived.by(() => {
    try { return new URL(url).searchParams.get("query")?.trim() ?? ""; } catch { return ""; }
  });
</script>

{#if place}
  <Button {variant} {size} aria-haspopup="dialog" onclick={() => { toast.dismiss(); open = true; }}>Directions</Button>
  <DirectionsSheet address={place} bind:open />
{:else}
  <Button {variant} {size} href={url} target="_blank" rel="noopener noreferrer">Directions</Button>
{/if}
