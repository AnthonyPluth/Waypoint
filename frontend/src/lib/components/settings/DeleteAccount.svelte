<script lang="ts">
  import { errMsg } from "$lib/act";
  import { ApiError } from "$lib/api";
  import type { AccountDeleted, AccountDeletion } from "$lib/api-types";
  import { Button } from "$lib/components/ui/button";
  import { ConfirmDialog } from "$lib/components/ui/confirm-dialog";
  import { apiCall } from "$lib/contract";
  import { draftGuard } from "$lib/drafts.svelte";
  import { clearRouteCache } from "$lib/driving-routes";
  import { clearSnapshots } from "$lib/map-snapshots";
  import { clearSaved } from "$lib/offline";
  import { endShellSession } from "$lib/offline-shell";

  type Stage = "loading" | "unread" | "ready" | "unsure" | "done";
  const NAMED = 5;
  const READ_WAIT = 20_000;
  const DELETE_WAIT = 60_000;
  const CLEAR_WAIT = 3_000;

  let shown = $state(false);
  let stage = $state<Stage>("loading");
  let plan = $state<AccountDeletion | null>(null);
  let problem = $state("");
  let deleting = $state(false);
  let google = $state<"revoked" | "left" | "unknown">("revoked");
  let leftHere = $state(false);
  let redirect = "/auth/signed-out";
  let clearing: Promise<void> = Promise.resolve();
  let asked = 0;

  draftGuard({ dirty: () => false, saving: () => deleting || stage === "done", discard: () => undefined });

  const status = (err: unknown) => (err instanceof ApiError ? err.status : 0);
  const saysNo = (err: unknown) => err instanceof ApiError && (err.status === 401 || typeof err.data.error === "string");
  const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

  const read = (background = false) => apiCall<"GET /api/account/deletion">("/api/account/deletion", { background, timeout: READ_WAIT });

  async function load(said = "") {
    const mine = ++asked;
    stage = "loading";
    problem = said;
    try {
      const found = await read();
      if (mine !== asked) return;
      plan = found;
      stage = "ready";
    } catch (err) {
      if (mine !== asked) return;
      problem = errMsg(err);
      stage = "unread";
    }
  }

  function start() {
    plan = null;
    shown = true;
    void load();
  }

  async function forgetHere() {
    clearRouteCache();
    clearSnapshots();
    try { await clearSaved(); } catch { leftHere = true; }
  }

  function finished(reply: AccountDeleted | null) {
    google = reply === null ? "unknown" : reply.revoked ? "revoked" : "left";
    redirect = reply?.redirect ?? redirect;
    problem = "";
    stage = "done";
    clearing = forgetHere();
  }

  async function remove(snapshot: string) {
    deleting = true;
    problem = "";
    try {
      finished(await apiCall<"POST /api/account/deletion">("/api/account/deletion", { method: "POST", body: { confirm: true, snapshot }, last: true, timeout: DELETE_WAIT }));
    } catch (err) {
      if (status(err) === 409) await load(errMsg(err));
      else if (saysNo(err)) problem = `Nothing was deleted. ${errMsg(err)}`;
      else stage = "unsure";
    } finally {
      deleting = false;
    }
  }

  async function check() {
    const mine = ++asked;
    try {
      const found = await read(true);
      if (mine !== asked) return;
      plan = found;
      problem = "Nothing was deleted: your account is still here.";
      stage = "ready";
    } catch (err) {
      if (mine !== asked) return;
      if (status(err) === 401) finished(null);
      else problem = errMsg(err);
    }
  }

  async function leave() {
    await Promise.race([clearing, new Promise((go) => setTimeout(go, CLEAR_WAIT))]);
    if (!endShellSession()) location.href = redirect;
  }

  async function confirm() {
    if (stage === "unread") void load();
    else if (stage === "unsure") await check();
    else if (stage === "done") await leave();
    else if (plan) await remove(plan.snapshot);
    return false;
  }

  function setShown(on: boolean) {
    if (stage === "done") { void leave(); return; }
    shown = on;
    if (!on) asked++;
  }

  const LABEL: Record<Stage, string> = { loading: "Delete my account", unread: "Try again", ready: "Delete my account", unsure: "Check again", done: "Done" };
</script>

<div class="row">
  <div class="min-w-0 flex-1">
    <p class="font-medium">Delete account</p>
    <p class="text-sm text-muted-foreground">Deletes your account and everything that’s only yours.</p>
  </div>
  <Button variant="outline" aria-label="Delete account…" onclick={start}>Delete…</Button>
</div>

{#snippet forGood()}<strong class="font-medium text-foreground">This can’t be undone.</strong>{/snippet}

{#snippet trips(list: AccountDeletion["deleted_trips"])}
  <ul class="list-disc space-y-0.5 pl-5 text-foreground">
    {#each list.slice(0, NAMED) as t (t.id)}<li class="break-words">{t.name}</li>{/each}
    {#if list.length > NAMED}<li>and {list.length - NAMED} more</li>{/if}
  </ul>
{/snippet}

<ConfirmDialog bind:open={() => shown, setShown} alert title={stage === "done" ? "Your account is deleted" : "Delete your account?"}
  confirmLabel={LABEL[stage]} cancelLabel={stage === "done" ? null : stage === "unsure" ? "Close" : "Cancel"}
  busyLabel={stage === "ready" ? "Deleting…" : stage === "unsure" ? "Checking…" : LABEL[stage]}
  destructive={stage === "ready" || stage === "loading"} disabled={stage === "loading"} onconfirm={confirm}>
  {#snippet description()}
    <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
    <div class="flex max-h-[calc(100dvh-15rem)] flex-col gap-2 overflow-y-auto overscroll-contain" role="region" aria-label="What this deletes" aria-live="polite" tabindex="0" data-testid="account-deletion">
      {#if problem && stage !== "unread"}<p class="text-signal-ink" role="alert">{problem}</p>{/if}
      {#if stage === "loading"}
        <p>Checking what would be deleted…</p>
      {:else if stage === "unread"}
        <p>Waypoint couldn’t check what would be deleted, so nothing has been. {problem}</p>
      {:else if stage === "unsure"}
        <p>Waypoint didn’t answer, so your account may already be deleted. Check your connection, then check again.</p>
      {:else if stage === "done"}
        <p>{plan?.last_member ? "Everything in this Waypoint is gone." : "Your account and everything that was only yours are gone from this Waypoint."}</p>
        {#if google !== "revoked"}
          <p>
            {google === "left" ? "Waypoint couldn’t tell Google to end its access to your Gmail." : "If you had connected Gmail, check that Google ended Waypoint’s access."}
            Remove Waypoint at <a class="underline underline-offset-2" href="https://myaccount.google.com/permissions" target="_blank" rel="noopener noreferrer">myaccount.google.com/permissions</a>.
          </p>
        {/if}
        {#if leftHere}<p>The trips saved on this device couldn’t be removed. Clear this site’s data in your browser to remove them.</p>{/if}
      {:else if plan}
        {#if plan.last_member}
          <p>{@render forGood()} You’re the only member, so it deletes everything in this Waypoint: your account, every trip, the guests, all saved numbers, connected mailboxes and their emails, photo libraries and the household’s settings.</p>
          {#if plan.deleted_trips.length}
            <p>{plan.deleted_trips.length === 1 ? "This trip goes:" : `These ${plan.deleted_trips.length} trips go:`}</p>
            {@render trips(plan.deleted_trips)}
            <p>To keep a trip, someone else has to sign in first and be added to it.</p>
          {/if}
        {:else}
          <p>{@render forGood()} It deletes your account and everything that’s only yours: your saved numbers, connected mailboxes and their emails, photo libraries, reminders and calendar feed. It signs you out on every device and disconnects your assistants.</p>
          {#if plan.deleted_trips.length}
            <p>{plan.deleted_trips.length === 1 ? "This trip goes too, because no other member would see it without you:" : `These ${plan.deleted_trips.length} trips go too, because no other member would see them without you:`}</p>
            {@render trips(plan.deleted_trips)}
            <p>To keep {plan.deleted_trips.length === 1 ? "it" : "one"}, add another member to it first.</p>
          {/if}
          {#if plan.kept_trips}
            <p>{count(plan.kept_trips, "trip")} {plan.kept_trips === 1 ? "stays for the members who can see it" : "stay for the members who can see them"}, with you taken off.{#if plan.deleted_bookings}{" "}{count(plan.deleted_bookings, "booking")} on {plan.kept_trips === 1 ? "it" : "them"} {plan.deleted_bookings === 1 ? "was only yours and is" : "were only yours and are"} deleted.{/if}</p>
          {/if}
        {/if}
        <p>Backups already made aren’t changed, and neither is the account you sign in with.</p>
      {/if}
    </div>
  {/snippet}
</ConfirmDialog>
