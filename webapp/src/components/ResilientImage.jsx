export default function ResilientImage({ src, ...props }) {
  function retryOnce(event) {
    const image = event.currentTarget;
    if (image.dataset.retried) return;
    image.dataset.retried = "true";
    // Changing a signed URL would invalidate its signature.
    image.src = src;
  }

  return <img key={src} src={src} onError={retryOnce} {...props} />;
}
