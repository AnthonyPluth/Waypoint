<script lang="ts">
  import { act, ignoreFailure } from "$lib/act";
  import { refreshState } from "$lib/app.svelte";
  import { lengthProblem, LOCKED } from "$lib/backup-password";
  import { Button } from "$lib/components/ui/button";
  import { Input } from "$lib/components/ui/input";
  import { savePhoneBackup } from "$lib/offline-shell";
  import { tick } from "svelte";
  import { toast } from "svelte-sonner";

  let { last }: { last: string | null } = $props();

  let choosing = $state(false);
  let password = $state("");
  let again = $state("");
  let problem = $state("");
  let wrongField = $state<"password" | "again" | null>(null);
  let saving = $state(false);
  let passwordField = $state<HTMLInputElement | null>(null);
  let againField = $state<HTMLInputElement | null>(null);
  let openButton = $state<HTMLElement | null>(null);

  function say(text: string, field: typeof wrongField) { problem = text; wrongField = field; }

  async function open() {
    choosing = true;
    await tick();
    passwordField?.focus();
  }

  async function close() {
    choosing = false; password = ""; again = "";
    say("", null);
    await tick();
    openButton?.focus();
  }

  async function save(e: SubmitEvent) {
    e.preventDefault();
    const tooShortOrLong = lengthProblem(password);
    if (tooShortOrLong) { say(tooShortOrLong, "password"); passwordField?.focus(); return; }
    if (password !== again) { say("The passwords don’t match.", "again"); againField?.focus(); return; }
    say("", null);
    await act(async () => {
      const saved = await savePhoneBackup(password);
      await close();
      if (!saved) return;
      toast.success("Backup saved");
      await refreshState().catch(ignoreFailure);
    }, { busy: (on) => (saving = on), onError: () => say("The backup couldn’t be saved. Try again.", null) });
  }
</script>

{#snippet about()}
  <div>
    <p id="backup-title" class="font-medium">Back up everything</p>
    <p class="text-sm text-muted-foreground">{last ? `Last backup ${last}.` : "No backup saved yet."} Anyone who has the file can read your trips, so keep it private.</p>
  </div>
{/snippet}

{#if choosing}
  <form class="row flex-col items-stretch gap-4" onsubmit={save} aria-labelledby="backup-title">
    {@render about()}
    <p id="backup-password-use" class="text-sm">A password locks the {LOCKED} in the file: if you forget it, your trips come back without them.</p>
    {#if problem}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{problem}</p>{/if}
    <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Password</span>
      <Input bind:ref={passwordField} bind:value={password} type="password" name="new-password" autocomplete="new-password" autocapitalize="none" spellcheck={false}
        aria-describedby="backup-password-use" aria-invalid={wrongField === "password"} /></label>
    <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Password again</span>
      <Input bind:ref={againField} bind:value={again} type="password" name="new-password-again" autocomplete="new-password" autocapitalize="none" spellcheck={false}
        aria-invalid={wrongField === "again"} /></label>
    <div class="flex flex-wrap gap-2">
      <Button type="submit" disabled={saving}>{saving ? "Saving…" : "Save backup"}</Button>
      <Button type="button" variant="outline" disabled={saving} onclick={close}>Cancel</Button>
    </div>
  </form>
{:else}
  <div class="row">
    {@render about()}
    <Button bind:ref={openButton} onclick={open}>Save backup</Button>
  </div>
{/if}
