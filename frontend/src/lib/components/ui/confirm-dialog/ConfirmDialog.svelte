<script lang="ts">
  import { Button } from "$lib/components/ui/button";
  import { Input } from "$lib/components/ui/input";
  import { cn } from "$lib/utils";
  import { AlertDialog, Dialog } from "bits-ui";
  import { tick, type Snippet } from "svelte";

  let { open = $bindable(false), title, description, confirmLabel = "Confirm", cancelLabel = "Cancel", busyLabel, destructive = false,
    typeToConfirm, disabled = false, alert = false, returnFocus, onconfirm }: {
    open?: boolean; title: string; description?: string | Snippet; confirmLabel?: string; cancelLabel?: string | null; busyLabel?: string;
    destructive?: boolean; typeToConfirm?: string; disabled?: boolean; alert?: boolean; returnFocus?: () => HTMLElement | null | undefined; onconfirm: () => unknown;
  } = $props();

  const Parts = $derived(alert ? AlertDialog : Dialog);
  let typed = $state("");
  let busy = $state(false);
  let box = $state<HTMLInputElement | null>(null);
  let cancel = $state<HTMLElement | null>(null);
  let go = $state<HTMLElement | null>(null);
  $effect(() => { if (open) typed = ""; });
  const ready = $derived(!busy && !disabled && (!typeToConfirm || typed.trim() === typeToConfirm.trim()));

  async function confirm(e: SubmitEvent) {
    e.preventDefault();
    if (!ready) return;
    busy = true;
    try { if ((await onconfirm()) !== false) open = false; }
    finally { busy = false; }
    await tick();
    if (open && !go?.closest("form")?.contains(document.activeElement)) go?.focus();
  }
</script>

<Parts.Root bind:open={() => open, (v) => { if (!busy) open = v; }}>
  <Parts.Portal>
    <Parts.Overlay data-slot="confirm-overlay"
      class="fixed inset-0 z-[62] bg-black/60 data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0" />
    <Parts.Content data-slot="confirm-dialog" onOpenAutoFocus={(e) => { e.preventDefault(); (box ?? cancel)?.focus(); }}
      onCloseAutoFocus={(e) => { const target = returnFocus?.(); if (target?.isConnected) { e.preventDefault(); target.focus(); } }}
      class="bg-card text-card-foreground fixed top-1/2 left-1/2 z-[62] w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-2xl border p-5 shadow-2xl outline-none data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95 duration-150">
      <form class="flex flex-col gap-4" onsubmit={confirm}>
        <Parts.Title class="text-foreground text-base font-semibold">{title}</Parts.Title>
        {#if description}
          <Parts.Description class="text-muted-foreground flex flex-col gap-2 text-sm leading-relaxed">
            {#if typeof description === "string"}<p>{description}</p>{:else}{@render description()}{/if}
          </Parts.Description>
        {/if}
        {#if typeToConfirm}
          <label class="flex flex-col gap-1.5 text-sm text-muted-foreground">
            <span>Type <strong class="text-foreground font-mono">{typeToConfirm}</strong> to confirm</span>
            <Input bind:ref={box} bind:value={typed} autocomplete="off"
              autocapitalize={typeToConfirm === typeToConfirm.toUpperCase() ? "characters" : "off"} spellcheck={false} disabled={busy} />
          </label>
        {/if}
        <div class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          {#if cancelLabel !== null}<Button bind:ref={cancel} variant="outline" disabled={busy} onclick={() => (open = false)}>{cancelLabel}</Button>{/if}
          <Button bind:ref={go} type="submit" variant={destructive ? "destructive" : "default"} disabled={!ready}
            class={cn(busy && "cursor-progress")}>{busy ? (busyLabel ?? confirmLabel) : confirmLabel}</Button>
        </div>
      </form>
    </Parts.Content>
  </Parts.Portal>
</Parts.Root>
