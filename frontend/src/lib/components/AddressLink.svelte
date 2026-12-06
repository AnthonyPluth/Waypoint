<script lang="ts">
  import { toast } from "svelte-sonner";

  let { address, text = address, class: klass = "", multiline = false }: { address: string; text?: string; class?: string; multiline?: boolean } = $props();

  async function copy() {
    try { await navigator.clipboard.writeText(address); toast.success("Copied"); }
    catch { toast("Couldn’t copy it: select the address instead."); }
  }
</script>

<button type="button" class={`${multiline ? "whitespace-pre-line break-words " : ""}rounded-md text-left underline-offset-2 hover:underline phone:min-h-11 focus-visible:ring-ring/50 focus-visible:ring-[3px] focus-visible:outline-none ${klass}`}
  aria-label={`Copy address ${address}`} onclick={copy}>{text}</button>
