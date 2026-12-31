<script lang="ts">
  import type { SharedEmail } from "$lib/api-types";
  import MessageView from "$lib/components/MessageView.svelte";
  import { Button } from "$lib/components/ui/button";
  import { dayLabel } from "$lib/trips";
  import Mail from "@lucide/svelte/icons/mail";

  type Props = { email: SharedEmail; always: boolean; open: boolean };
  let { email, always, open = $bindable() }: Props = $props();

  const uid = $props.id();
  const shown = $derived(always || open);
  const pictures = $derived(Object.fromEntries(email.images.map((image, n) => [n, `data:${image.type};base64,${image.data}`])));
  const about = $derived([email.sender_domain, email.received && `Sent ${dayLabel(`${email.received}T00:00`)}`].filter(Boolean).join(" · "));
</script>

<section class="rounded-booking bg-card p-4 text-card-foreground" aria-label="The email you shared" data-testid="shared-mail">
  <div class="flex items-center gap-3">
    <Mail class="size-[26px] shrink-0 text-muted-foreground" stroke-width={1.9} aria-hidden="true" />
    <div class="min-w-0 flex-1">
      <p class="line-clamp-2 break-words font-medium">{email.subject ?? "The email you shared"}</p>
      {#if about}<p class="break-words text-sm text-muted-foreground">{about}</p>{/if}
    </div>
    {#if !always}<Button variant="outline" size="sm" aria-expanded={open} aria-controls={`${uid}-email`} onclick={() => (open = !open)}>{open ? "Hide email" : "Show email"}</Button>{/if}
  </div>
  <div id={`${uid}-email`} class="mt-3" hidden={!shown}>
    {#if shown}<MessageView text={email.text} html={email.html} truncated={email.truncated} held={pictures} />{/if}
  </div>
  <p class="mt-3 text-sm text-muted-foreground">Waypoint doesn’t keep this email. Once you leave this page, it’s gone from here.</p>
</section>
