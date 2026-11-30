<script lang="ts">
  import Copy from "@lucide/svelte/icons/copy";
  import { toast } from "svelte-sonner";

  let { code, class: klass = "", label = "Confirmation code" }: { code: string; class?: string; label?: string } = $props();

  async function copy() {
    try { await navigator.clipboard.writeText(code); toast.success("Copied"); }
    catch { toast("Couldn’t copy it: select the code instead."); }
  }
</script>

<button type="button" class={`flex min-h-16 w-full cursor-pointer items-center justify-between gap-3 rounded-xl bg-secondary px-4 py-3 text-left transition-colors hover:bg-input focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none ${klass}`}
  aria-label={`Copy ${label.toLowerCase()} ${code}`} onclick={copy} data-copy-field>
  <span class="min-w-0">
    <span class="block text-[13px] text-muted-foreground">{label}</span>
    <span class="code block break-all text-[34px] leading-tight">{code}</span>
  </span>
  <span class="inline-flex shrink-0 items-center gap-1.5 text-[15px] font-semibold text-primary" aria-hidden="true"><Copy class="size-4" />Copy</span>
</button>
