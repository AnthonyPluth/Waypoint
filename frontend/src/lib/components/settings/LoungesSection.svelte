<script lang="ts">
  import { act, errMsg } from "$lib/act";
  import type { LoungeSettings } from "$lib/api-types";
  import ServerSettingsOff from "$lib/components/settings/ServerSettingsOff.svelte";
  import { Button } from "$lib/components/ui/button";
  import { apiCall } from "$lib/contract";
  import { toast } from "svelte-sonner";
  import { onDestroy, onMount } from "svelte";

  let saved = $state<LoungeSettings | null>(null);
  let problem = $state("");
  let settle: ReturnType<typeof setTimeout> | undefined;
  let formError = $state("");
  let choosing = $state(false);
  let looking = $state(false);
  let lookup = $state("");

  async function load() {
    try { saved = await apiCall<"GET /api/lounge-settings">("/api/lounge-settings"); problem = ""; }
    catch (err) { problem = errMsg(err); }
  }
  onMount(load);
  onDestroy(() => clearTimeout(settle));

  const lookUp = () => {
    formError = "";
    lookup = "";
    clearTimeout(settle);
    return act(async () => {
      await apiCall<"POST /api/lounges/refresh">("/api/lounges/refresh", { method: "POST" });
      lookup = "Looking up lounges for upcoming flights…";
      settle = setTimeout(() => (lookup = "Started. Lounges will appear on each flight once read."), 5000);
    }, { busy: (on) => (looking = on), onError: (m) => (formError = m) });
  };
  const choose = (network: string, on: boolean) => {
    if (!saved) return;
    formError = "";
    const next = on ? [...saved.networks, network] : saved.networks.filter((n) => n !== network);
    return act(async () => {
      saved = await apiCall<"POST /api/lounge-settings">("/api/lounge-settings", { method: "POST", body: { networks: next } });
      toast.success("Saved");
    }, { busy: (now) => (choosing = now), onError: (m) => (formError = m) });
  };
</script>

<section aria-labelledby="lounges-title" class="space-y-2">
  <h2 id="lounges-title" class="eyebrow px-1">Airport lounges</h2>
  <div class="rows">
    {#if problem}
      <div class="row"><p class="text-sm text-signal-ink" role="status">{problem}</p><Button variant="outline" onclick={load}>Try again</Button></div>
    {:else if !saved}
      <div class="row"><p class="text-sm text-muted-foreground">Loading…</p></div>
    {:else}
      <div class="row">
        {#if saved.enabled}<p class="text-sm text-muted-foreground" role="status">On.</p>
        {:else}<ServerSettingsOff missing={saved.missing} invalid={saved.invalid} />{/if}
        <Button type="button" variant="outline" disabled={looking || !saved.enabled} onclick={lookUp}>{looking ? "Starting…" : "Look up lounges now"}</Button>
        {#if formError}<p class="basis-full rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{formError}</p>{/if}
        {#if lookup}<p class="basis-full text-sm text-muted-foreground" role="status">{lookup}</p>{/if}
      </div>
      <fieldset class="row flex-col items-stretch gap-1" disabled={choosing}>
        <legend class="float-left text-sm font-medium">Lounge networks your household belongs to</legend>
        {#each saved.known as network (network)}
          <label class="flex min-h-11 items-center gap-3 text-sm"><input type="checkbox" class="size-5 shrink-0" checked={saved.networks.includes(network)} onchange={(e) => choose(network, e.currentTarget.checked)} />{network}</label>
        {/each}
      </fieldset>
    {/if}
  </div>
</section>
