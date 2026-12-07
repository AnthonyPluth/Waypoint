<script lang="ts">
  import { act, errMsg } from "$lib/act";
  import type { FlightAwareSettings } from "$lib/api-types";
  import { Badge } from "$lib/components/ui/badge";
  import { Button } from "$lib/components/ui/button";
  import { Input } from "$lib/components/ui/input";
  import { apiCall } from "$lib/contract";
  import { loadFlightStatus } from "$lib/flightstatus.svelte";
  import { toast } from "svelte-sonner";
  import { onMount } from "svelte";

  let saved = $state<FlightAwareSettings | null>(null);
  let problem = $state("");
  let key = $state("");
  let limit = $state<string | number>("");
  let formError = $state("");
  let saving = $state(false);

  const adopt = (s: FlightAwareSettings) => { saved = s; key = ""; limit = String(s.limit); };

  async function load() {
    try { adopt(await apiCall<"GET /api/flightaware-settings">("/api/flightaware-settings")); problem = ""; }
    catch (err) { problem = errMsg(err); }
  }
  onMount(load);

  async function send(body: { key?: string; limit?: number }, done: string) {
    formError = "";
    await act(async () => {
      adopt(await apiCall<"POST /api/flightaware-settings">("/api/flightaware-settings", { method: "POST", body }));
      toast.success(done);
      void loadFlightStatus();
    }, { busy: (on) => (saving = on), onError: (m) => (formError = m) });
  }

  const at = (t: string) => new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(new Date(t));
  function pausedText(p: NonNullable<FlightAwareSettings["paused"]>): string {
    if (p.reason === "limit") return `Monthly limit reached: FlightAware isn’t asked again until ${new Date(p.until).toLocaleDateString(undefined, { month: "short", day: "numeric" })}.`;
    if (p.reason === "key") return `FlightAware didn’t accept this key, so it isn’t asked until ${at(p.until)}. Check the key, then save it again to try now.`;
    return `FlightAware says Waypoint has made too many requests, so it isn’t asked until ${at(p.until)}.`;
  }

  function save(e: SubmitEvent) {
    e.preventDefault();
    const body: { key?: string; limit?: number } = {};
    if (key.trim()) body.key = key.trim();
    if (String(limit).trim() !== String(saved?.limit)) body.limit = Number(limit);
    if (!Object.keys(body).length) { formError = "Enter a key or change the monthly limit first."; return; }
    return send(body, "FlightAware settings saved");
  }
</script>

<section aria-labelledby="flightaware-title" class="space-y-2">
  <h2 id="flightaware-title" class="eyebrow px-1">FlightAware flight status</h2>
  <p class="px-1 text-sm text-muted-foreground">Gates, terminals and baggage claim for flights about two days out or less, from FlightAware’s AeroAPI.</p>
  <details class="px-1 text-sm text-muted-foreground"><summary class="cursor-pointer py-1">What is sent, and what it costs</summary><p class="mt-2">Once a key is saved, Waypoint asks FlightAware (aeroapi.flightaware.com) about each flight that is within about two days: only its flight number and a time window around its departure go, never a name or a confirmation code. If FlightAware has no such flight, or fails, Waypoint asks AeroDataBox when that is set up. AeroAPI charges per request, with a monthly free allowance, and its personal-use terms apply: check FlightAware’s current price and terms. Waypoint stops asking for the rest of the month once the monthly limit below is used.</p></details>
  <div class="rows">
    {#if problem}
      <div class="row"><p class="text-sm text-signal-ink" role="status">{problem}</p><Button variant="outline" onclick={load}>Try again</Button></div>
    {:else if !saved}
      <div class="row"><p class="text-sm text-muted-foreground">Loading…</p></div>
    {:else}
      <form class="row flex-col items-stretch gap-4" onsubmit={save} aria-labelledby="flightaware-title">
        <div class="flex items-center justify-between gap-3 text-sm">
          <span class="font-medium">AeroAPI key</span>
          <Badge variant="outline" data-testid="flightaware-key-state">{saved.has_key ? "Set" : "Not set"}</Badge>
        </div>
        <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">{saved.has_key ? "Replace the key" : "Key"}</span>
          <Input bind:value={key} type="password" maxlength={200} autocomplete="off" spellcheck={false} placeholder={saved.has_key ? "Paste a new key" : "Paste your AeroAPI key"} />
          <span class="text-muted-foreground">Kept on the server, encrypted, and never shown again. Remove it to turn this source off.</span></label>
        <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Monthly limit</span>
          <Input bind:value={limit} type="number" inputmode="numeric" min={1} max={100000} autocomplete="off" />
          <span class="text-muted-foreground">Requests Waypoint may make this month before it pauses until the next.</span></label>
        <p class="text-sm" data-testid="flightaware-usage">{saved.used} of {saved.limit} requests used this month</p>
        {#if saved.paused}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="status" data-testid="flightaware-paused">{pausedText(saved.paused)}</p>{/if}
        {#if formError}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{formError}</p>{/if}
        <div class="flex flex-wrap gap-2">
          <Button type="submit" disabled={saving}>{saving ? "Saving…" : "Save"}</Button>
          {#if saved.has_key}<Button type="button" variant="outline" disabled={saving} onclick={() => send({ key: "" }, "FlightAware key removed")}>Remove key</Button>{/if}
        </div>
      </form>
    {/if}
  </div>
</section>
