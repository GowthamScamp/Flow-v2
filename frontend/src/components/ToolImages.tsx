import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { ChevronLeft, ChevronRight, ImageIcon, X } from "lucide-react";
import { useAttachmentImageUrl } from "../hooks/useAttachmentImage";
import { useReturnFocus } from "../lib/returnFocus";

/** What a screen reader hears for image `index` of `count` that `what` made. */
export function screenshotAlt(what: string, index: number, count: number): string {
  return count > 1 ? `Screenshot ${index + 1} of ${count} from ${what}` : `Screenshot from ${what}`;
}

/** One authenticated thumbnail; a placeholder icon until its bytes arrive. */
function Thumbnail({ id, alt, onOpen }: { id: string; alt: string; onOpen: () => void }) {
  const url = useAttachmentImageUrl(id);
  return (
    <button type="button" className="tool-image-thumb" onClick={onOpen} aria-label={`Open ${alt}`}>
      {url ? <img src={url} alt={alt} /> : <ImageIcon aria-hidden size={18} />}
    </button>
  );
}

/**
 * The images a call made (screenshots), as a row of thumbnails under its
 * header; any one opens full size in the lightbox. `what` names the step for
 * the alt text ("Look at the screen").
 */
export function ToolImageStrip({ images, what }: { images: readonly string[]; what: string }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!images.length) return null;
  return (
    <div className="tool-images" role="group" aria-label={`Screenshots from ${what}`}>
      {images.map((id, index) => (
        <Thumbnail
          key={id}
          id={id}
          alt={screenshotAlt(what, index, images.length)}
          onOpen={() => setOpen(index)}
        />
      ))}
      {open !== null && (
        <ImageLightbox
          images={images}
          index={open}
          what={what}
          onIndexChange={setOpen}
          onClose={() => setOpen(null)}
        />
      )}
    </div>
  );
}

/**
 * An image at full size over the window. Esc or Close shuts it, focus stays
 * inside while it is open and returns to the thumbnail after, and with more
 * than one image the arrow keys (or the buttons) step through them.
 */
export function ImageLightbox({
  images,
  index,
  what,
  onIndexChange,
  onClose,
}: {
  images: readonly string[];
  index: number;
  what: string;
  onIndexChange?: (index: number) => void;
  onClose: () => void;
}) {
  const id = images[index] ?? null;
  const url = useAttachmentImageUrl(id);
  const returnFocus = useReturnFocus();
  const alt = screenshotAlt(what, index, images.length);
  const many = images.length > 1 && onIndexChange !== undefined;
  const step = (delta: number) => onIndexChange?.((index + delta + images.length) % images.length);

  return (
    <Dialog.Root open onOpenChange={(next) => !next && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="image-lightbox-backdrop" />
        <Dialog.Content
          className="image-lightbox"
          aria-describedby={undefined}
          {...returnFocus}
          onKeyDown={(event) => {
            if (!many) return;
            if (event.key === "ArrowRight") {
              event.preventDefault();
              step(1);
            } else if (event.key === "ArrowLeft") {
              event.preventDefault();
              step(-1);
            }
          }}
        >
          <header>
            <Dialog.Title className="image-lightbox-title">{alt}</Dialog.Title>
            <Dialog.Close className="icon-button" aria-label="Close">
              <X aria-hidden size={16} />
            </Dialog.Close>
          </header>
          <div className="image-lightbox-frame">
            {url ? (
              <img src={url} alt={alt} />
            ) : (
              <p className="image-lightbox-loading" role="status">
                Loading the image…
              </p>
            )}
          </div>
          {many && (
            <footer>
              <button type="button" className="icon-button" onClick={() => step(-1)}>
                <ChevronLeft aria-hidden size={16} />
                <span className="sr-only">Previous image</span>
              </button>
              <span aria-live="polite">
                {index + 1} / {images.length}
              </span>
              <button type="button" className="icon-button" onClick={() => step(1)}>
                <ChevronRight aria-hidden size={16} />
                <span className="sr-only">Next image</span>
              </button>
            </footer>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
