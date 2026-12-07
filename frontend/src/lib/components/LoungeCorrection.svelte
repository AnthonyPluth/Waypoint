<script lang="ts">
  import { act, actGet } from "$lib/act";
  import type { Lounge } from "$lib/api-types";
  import { Button } from "$lib/components/ui/button";
  import { Sheet } from "$lib/components/ui/sheet";
  import { apiCall } from "$lib/contract";
  import { fixedNetworks, otherNetworks } from "$lib/lounges";
  import { toast } from "svelte-sonner";
  import { untrack } from "svelte";

  let { open = $bindable(false), iata, lounge, onchanged }: { open?: boolean; iata: string; lounge: Lounge; onchanged: () => void | Promise<void> } = $props();

  let known = $state<string[]>([]);
  let chosen = $state<string[]>([]);
  let error = $state("");
  let busy = $state(false);
  let opened = false;

  const read = $derived(fixedNetworks(lounge.networks));
  const unchanged = $derived(chosen.length === read.length && chosen.every((n) => read.includes(n)));
  const others = $derived(otherNetworks(lounge.networks));

  $effect(() => {
    if (open && !opened) {
      untrack(() => { chosen = [...read]; error = ""; });
      void actGet(() => apiCall<"GET /api/lounge-settings">("/api/lounge-settings"), { onError: (m) => (error = m) }).then((got) => { if (got) known = got.known; });
    }
    opened = open;
  });

  const toggle = (network: string, on: boolean) => { chosen = on ? [...chosen, network] : chosen.filter((n) => n !== network); };

  const send = (networks: string[] | null, done: string) => act(async () => {
    await apiCall<"POST /api/lounges/corrections">("/api/lounges/corrections", { method: "POST", body: { iata, name: lounge.name, terminal: lounge.terminal, networks } });
    toast.success(done);
    open = false;
    await onchanged();
  }, { busy: (on) => (busy = on), onError: (m) => (error = m) });
</script>

<Sheet bind:open title="Correct access" description={lounge.name}>
  <form class="flex flex-col gap-4" onsubmit={(e) => { e.preventDefault(); if (!unchanged && !busy) void send(chosen, "Access corrected"); }} data-lounge-correction>
    <p class="text-sm text-muted-foreground">Tick the networks that let you into this lounge. Everyone in your household sees this answer, and it stays when the airport’s lounges are read again. Nothing about it is sent anywhere.</p>
    {#if error}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{error}</p>{/if}
    <fieldset class="flex flex-col gap-1 border-0 p-0" disabled={busy}>
      <legend class="mb-1 text-sm font-medium">Networks that let you in</legend>
      {#each known as network (network)}
        <label class="flex min-h-11 items-center gap-3 text-sm"><input type="checkbox" class="size-5 shrink-0" checked={chosen.includes(network)} onchange={(e) => toggle(network, e.currentTarget.checked)} />{network}</label>
      {/each}
    </fieldset>
    {#if others.length}<p class="text-caption text-muted-foreground">The web pages also name {others.join(", ")}. That stays as read.</p>{/if}
    <div class="flex flex-wrap gap-2">
      <Button type="submit" disabled={busy || unchanged || !known.length}>{busy ? "Saving…" : "Save"}</Button>
      {#if lounge.corrected}<Button type="button" variant="outline" disabled={busy} onclick={() => void send(null, "Back to what was read")}>Back to what was read</Button>{/if}
    </div>
  </form>
</Sheet>
