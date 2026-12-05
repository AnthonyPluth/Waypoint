<script lang="ts">
  import { act, errMsg } from "$lib/act";
  import type { LoungeSettings } from "$lib/api-types";
  import { Button } from "$lib/components/ui/button";
  import { Input } from "$lib/components/ui/input";
  import { apiCall } from "$lib/contract";
  import { toast } from "svelte-sonner";
  import { onDestroy, onMount } from "svelte";

  let saved = $state<LoungeSettings | null>(null);
  let problem = $state("");
  let address = $state("");
  let settle: ReturnType<typeof setTimeout> | undefined;
  let formError = $state("");
  let saving = $state(false);
  let choosing = $state(false);
  let looking = $state(false);
  let lookup = $state("");

  async function load() {
    try { saved = await apiCall<"GET /api/lounge-settings">("/api/lounge-settings"); problem = ""; }
    catch (err) { problem = errMsg(err); }
  }
  onMount(load);
  onDestroy(() => clearTimeout(settle));

  const save = (body: { searxng_url?: string; networks?: string[] }, done: string, busy: (on: boolean) => void) => act(async () => {
    saved = await apiCall<"POST /api/lounge-settings">("/api/lounge-settings", { method: "POST", body });
    address = "";
    toast.success(done);
  }, { busy, onError: (m) => (formError = m) });

  function saveAddress(e: SubmitEvent) {
    e.preventDefault();
    formError = "";
    if (address.trim()) void save({ searxng_url: address.trim() }, "Address saved", (on) => (saving = on));
  }
  const removeAddress = () => { formError = ""; return save({ searxng_url: "" }, "Address removed", (on) => (saving = on)); };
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
    return save({ networks: next }, "Saved", (busy) => (choosing = busy));
  };
</script>

<section aria-labelledby="lounges-title" class="space-y-2">
  <h2 id="lounges-title" class="eyebrow px-1">Airport lounges</h2>
  <p class="px-1 text-sm text-muted-foreground">List the lounges at the airports on a flight, which ones your household can get into, and the nearest to the gate.</p>
  <details class="px-1 text-sm text-muted-foreground"><summary class="cursor-pointer py-1">What is sent, and where</summary><p class="mt-2">Off until an Ollama address (Mail &amp; review → AI) and your SearXNG address are both saved. The only thing sent to your SearXNG is an airport’s three-letter code, in one fixed search (“lounges at ORD airport terminals”). Waypoint then downloads up to three of the https pages that search listed, from public addresses only, and sends nothing about you to them. Never a trip’s name, a date, a person, a flight number or an email. The pages’ text goes to your own Ollama server, which lists the lounges. Waypoint keeps the result for each airport, with the date and the pages it came from. No key or paid service is needed.</p></details>
  <div class="rows">
    {#if problem}
      <div class="row"><p class="text-sm text-signal-ink" role="status">{problem}</p><Button variant="outline" onclick={load}>Try again</Button></div>
    {:else if !saved}
      <div class="row"><p class="text-sm text-muted-foreground">Loading…</p></div>
    {:else}
      <form class="row flex-col items-stretch gap-3" onsubmit={saveAddress} aria-labelledby="lounges-title">
        <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">SearXNG address</span>
          <Input type="text" inputmode="url" bind:value={address} maxlength={200} autocomplete="off" spellcheck={false} placeholder={saved.searxng_url || "http://searxng.local:8080"} />
          <span class="text-muted-foreground">{saved.searxng_url ? `Saved: ${saved.searxng_url}. Enter a new address to replace it.` : "The address of your own SearXNG, with no sign-in in it. Its settings.yml must enable json under search.formats."}</span></label>
        {#if !saved.ollama_ready}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="note">Lounges also need an Ollama address and model, under Mail &amp; review → AI.</p>
        {:else if saved.enabled}<p class="text-sm text-muted-foreground" role="status">Lounges are on.</p>{/if}
        {#if formError}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{formError}</p>{/if}
        <div class="flex flex-wrap gap-2">
          <Button type="submit" disabled={saving || !address.trim()}>{saving ? "Saving…" : "Save address"}</Button>
          {#if saved.searxng_url}<Button type="button" variant="outline" disabled={saving} onclick={removeAddress}>Remove address</Button>{/if}
          <Button type="button" variant="outline" disabled={looking || saving || !saved.enabled} onclick={lookUp}>{looking ? "Starting…" : "Look up lounges now"}</Button>
        </div>
        {#if !saved.searxng_url}<p class="text-sm text-muted-foreground">Save a SearXNG address to look up lounges now.</p>{/if}
        {#if lookup}<p class="text-sm text-muted-foreground" role="status">{lookup}</p>{/if}
      </form>
      <fieldset class="row flex-col items-stretch gap-1 border-0" disabled={choosing}>
        <legend class="mb-1 text-sm font-medium">Lounge networks your household belongs to</legend>
        <p class="mb-1 text-sm text-muted-foreground">One list for everyone. A lounge shows how you can get in when one of its networks is ticked.</p>
        {#each saved.known as network (network)}
          <label class="flex min-h-11 items-center gap-3 text-sm"><input type="checkbox" class="size-5 shrink-0" checked={saved.networks.includes(network)} onchange={(e) => choose(network, e.currentTarget.checked)} />{network}</label>
        {/each}
      </fieldset>
    {/if}
  </div>
</section>
