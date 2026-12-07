import { Trash } from "lucide-react";
import { useState } from "react";
import { useDeleteItem } from "../../api/queries.ts";
import type { LibraryItem } from "../../api/schemas.ts";
import { useToast } from "../../components/toast/useToast.ts";
import { Button } from "../../components/ui/Button.tsx";
import { Modal } from "../../components/ui/Modal.tsx";
import { apiErrorMessage } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";

interface DeleteDialogProps {
  item: LibraryItem;
  open: boolean;
  onClose: () => void;
  onDeleted: () => void;
}

export function DeleteDialog({ item, open, onClose, onDeleted }: DeleteDialogProps) {
  const { t } = useI18n();
  const toast = useToast();
  const remove = useDeleteItem();
  const [alsoFile, setAlsoFile] = useState(false);

  const confirm = () =>
    remove.mutate(
      { id: item.id, deleteFile: alsoFile },
      {
        onSuccess: () => {
          toast({ message: alsoFile ? t("delete.doneTrash") : t("delete.done") });
          onDeleted();
        },
        onError: (error) => toast({ tone: "error", message: apiErrorMessage(t, error) }),
      },
    );

  return (
    <Modal open={open} onClose={onClose} labelledBy="delete-title" describedBy="delete-body">
      <div className="flex size-11 items-center justify-center rounded-md bg-danger/12 text-danger">
        <Trash aria-hidden className="size-5" strokeWidth={1.75} />
      </div>
      <h2 id="delete-title" className="mt-4 font-display text-xl font-semibold [overflow-wrap:anywhere]">
        {t("delete.title", { title: item.title })}
      </h2>
      <p id="delete-body" className="mt-2 text-sm text-fg-muted">
        {t("delete.body")}
      </p>
      <label className="mt-5 flex min-h-11 cursor-pointer items-start gap-3 rounded-md border border-border bg-surface-2 p-3">
        <input
          type="checkbox"
          checked={alsoFile}
          onChange={(event) => setAlsoFile(event.target.checked)}
          className="mt-0.5 size-5 shrink-0 accent-primary"
        />
        <span>
          <span className="block text-sm font-medium text-fg">{t("delete.alsoFile")}</span>
          <span className="block text-sm text-fg-muted">{t("delete.alsoFileHint")}</span>
        </span>
      </label>
      <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button onClick={onClose} data-autofocus>
          {t("common.cancel")}
        </Button>
        <Button variant="danger" onClick={confirm} loading={remove.isPending}>
          {t("delete.confirm")}
        </Button>
      </div>
    </Modal>
  );
}
