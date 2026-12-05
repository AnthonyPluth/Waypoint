<script lang="ts">
  import { act, errMsg } from "$lib/act";
  import type { LoungeSettings } from "$lib/api-types";
  import { Button } from "$lib/components/ui/button";
  import { Input } from "$lib/components/ui/input";
  import { apiCall } from "$lib/contract";
  import { toast } from "svelte-sonner";
  import { onMount } from "svelte";

  let saved = $state<LoungeSettings | null>(null);
  let problem = $state("");
  let key = $state("");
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

  const save = (body: { web_key?: string; networks?: string[] }, done: string, busy: (on: boolean) => void) => act(async () => {
    saved = await apiCall<"POST /api/lounge-settings">("/api/lounge-settings", { method: "POST", body });
    key = "";
    toast.success(done);
  }, { busy, onError: (m) => (formError = m) });

  function saveKey(e: SubmitEvent) {
    e.preventDefault();
    formError = "";
    if (key.trim()) void save({ web_key: key.trim() }, "Key saved", (on) => (saving = on));
  }
  const removeKey = () => { formError = ""; return save({ web_key: "" }, "Key removed", (on) => (saving = on)); };
  const lookUp = () => {
    formError = "";
    lookup = "";
    return act(async () => {
      await apiCall<"POST /api/lounges/refresh">("/api/lounges/refresh", { method: "POST" });
      lookup = "Looking up lounges for upcoming flights…";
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
  <details class="px-1 text-sm text-muted-foreground"><summary class="cursor-pointer py-1">What is sent to ollama.com</summary><p class="mt-2">Off until an Ollama address (Mail &amp; review → AI) and an ollama.com key are both saved. The only thing sent to ollama.com is an airport’s three-letter code, in one fixed search (“lounges at ORD airport terminals”), and then the addresses of a few of the pages it found, with your key. Never a trip’s name, a date, a person, a flight number or an email. The pages’ text goes to your own Ollama server, which lists the lounges. Waypoint keeps the result for each airport, with the date and the pages it came from.</p></details>
  <div class="rows">
    {#if problem}
      <div class="row"><p class="text-sm text-signal-ink" role="status">{problem}</p><Button variant="outline" onclick={load}>Try again</Button></div>
    {:else if !saved}
      <div class="row"><p class="text-sm text-muted-foreground">Loading…</p></div>
    {:else}
      <form class="row flex-col items-stretch gap-3" onsubmit={saveKey} aria-labelledby="lounges-title">
        <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">ollama.com API key</span>
          <Input type="password" bind:value={key} maxlength={200} autocomplete="off" spellcheck={false} placeholder={saved.key_saved ? "Saved. Enter a new key to replace it" : "Paste your key"} />
          <span class="text-muted-foreground">{saved.key_saved ? "A key is saved, encrypted. It is never shown again." : "Make one in your ollama.com account. It is saved encrypted."}</span></label>
        {#if !saved.ollama_ready}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="note">Lounges also need an Ollama address and model, under Mail &amp; review → AI.</p>
        {:else if saved.enabled}<p class="text-sm text-muted-foreground" role="status">Lounges are on.</p>{/if}
        {#if formError}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{formError}</p>{/if}
        <div class="flex flex-wrap gap-2">
          <Button type="submit" disabled={saving || !key.trim()}>{saving ? "Saving…" : "Save key"}</Button>
          {#if saved.key_saved}<Button type="button" variant="outline" disabled={saving} onclick={removeKey}>Remove key</Button>{/if}
          <Button type="button" variant="outline" disabled={looking || saving || !saved.enabled} onclick={lookUp}>{looking ? "Starting…" : "Look up lounges now"}</Button>
        </div>
        {#if !saved.key_saved}<p class="text-sm text-muted-foreground">Save a key to look up lounges now.</p>{/if}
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
