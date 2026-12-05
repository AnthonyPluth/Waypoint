<script lang="ts">
  import { Sheet } from "$lib/components/ui/sheet";
  import { directionsFor } from "$lib/directions";

  let { address, open = $bindable(false) }: { address: string; open?: boolean } = $props();
</script>

<Sheet bind:open title="Get directions" description={address}>
  <ul class="flex flex-col gap-2">
    {#each directionsFor(address) as r (r.id)}
      <li><a class="flex min-h-11 items-center rounded-md border border-border px-4 font-medium hover:bg-accent focus-visible:ring-ring/50 focus-visible:ring-[3px] focus-visible:outline-none" href={r.url} target="_blank" rel="noopener noreferrer" onclick={() => (open = false)}>{r.label}</a></li>
    {/each}
  </ul>
</Sheet>
