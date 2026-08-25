export function absoluteExportUrl(url, origin) {
  return new URL(url, origin).toString();
}

export function exportShareContent({ eventName, photoCount, url }) {
  const introduction =
    photoCount === 1
      ? `Here is your photo from ${eventName}.`
      : `Here are your ${photoCount} selected photos from ${eventName}.`;
  const subject = `Photos from ${eventName}`;
  const body = [
    introduction,
    "",
    `Download: ${url}`,
    "",
    "This secure download link expires soon.",
  ].join("\n");

  return { subject, body };
}

export function exportProviderUrl(provider, content) {
  const { subject, body } = content;

  if (provider === "whatsapp") {
    return `https://wa.me/?text=${encodeURIComponent(body)}`;
  }

  if (provider === "email") {
    return `mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
  }

  if (provider === "outlook") {
    const url = new URL("https://outlook.office.com/mail/deeplink/compose");
    url.searchParams.set("subject", subject);
    url.searchParams.set("body", `${body}\n`);
    return url.toString();
  }

  throw new Error(`Unsupported export provider: ${provider}`);
}
