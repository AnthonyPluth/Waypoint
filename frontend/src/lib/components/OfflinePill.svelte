<script lang="ts">
  import { offline, offlineWorking, refreshOffline } from "$lib/offline.svelte";
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import { onMount } from "svelte";

  onMount(() => {
    if (!offline.checked) void refreshOffline();
  });
</script>

{#if offlineWorking()}
  <a href="#settings/offline" class="inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-lg text-[15px] font-medium text-status-ok-ink outline-none transition-opacity hover:opacity-80 focus-visible:ring-[3px] focus-visible:ring-ring/50"
    data-testid="offline-pill">
    <CircleCheck class="size-4 shrink-0" aria-hidden="true" /><span>Saved for offline</span>
  </a>
{/if}
