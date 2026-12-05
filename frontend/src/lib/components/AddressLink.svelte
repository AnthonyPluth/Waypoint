<script lang="ts">
  import DirectionsSheet from "$lib/components/DirectionsSheet.svelte";

  let { address, text = address, class: klass = "", multiline = false }: { address: string; text?: string; class?: string; multiline?: boolean } = $props();
  let open = $state(false);

  async function tap() {
    open = true;
    await navigator.clipboard?.writeText(address).catch(() => undefined);
  }
</script>

<button type="button" class={`${multiline ? "whitespace-pre-line break-words " : ""}rounded-md text-left underline-offset-2 hover:underline phone:min-h-11 focus-visible:ring-ring/50 focus-visible:ring-[3px] focus-visible:outline-none ${klass}`}
  aria-label={`Copy address ${address} and get directions`} onclick={tap}>{text}</button>

<DirectionsSheet {address} bind:open />
