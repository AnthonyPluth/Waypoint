<script lang="ts">
  import { Button } from "$lib/components/ui/button";

  type Props = { parsed: boolean; saving: boolean; onswap: () => void };
  let { parsed, saving, onswap }: Props = $props();
</script>

<div class="flex flex-col gap-2" role="group" aria-label="Which reading is right?" data-testid="readings">
  <p class="text-sm text-muted-foreground">Waypoint read this booking two ways and they didn’t line up. Pick the one that matches the email; it is added as one booking.</p>
  <div class="grid grid-cols-2 gap-1 rounded-xl bg-secondary p-1">
    <Button type="button" size="sm" variant={parsed ? "default" : "ghost"} aria-pressed={parsed} disabled={saving} onclick={() => { if (!parsed) onswap(); }}>Read from the email</Button>
    <Button type="button" size="sm" variant={parsed ? "ghost" : "default"} aria-pressed={!parsed} disabled={saving} onclick={() => { if (parsed) onswap(); }}>AI suggestion</Button>
  </div>
</div>
