// Kanban drag-and-drop: drag a card between Deal Stage columns, POST the
// move to /api/opportunities/<id>/stage (which writes an audited
// ActivityLog row — see app/routes/opportunities.py:move_stage). Native
// HTML5 drag-and-drop, no library, so this stays readable and dependency-free.

(function () {
  const board = document.getElementById("board");
  if (!board) return;

  let draggedCard = null;

  board.addEventListener("dragstart", (e) => {
    const card = e.target.closest(".board-card");
    if (!card) return;
    draggedCard = card;
    card.classList.add("dragging");
    e.dataTransfer.setData("text/plain", card.dataset.id);
    e.dataTransfer.effectAllowed = "move";
  });

  board.addEventListener("dragend", (e) => {
    const card = e.target.closest(".board-card");
    if (card) card.classList.remove("dragging");
    board.querySelectorAll(".board-col.drag-over").forEach((c) => c.classList.remove("drag-over"));
  });

  board.querySelectorAll(".board-col").forEach((col) => {
    col.addEventListener("dragover", (e) => {
      e.preventDefault();
      col.classList.add("drag-over");
    });
    col.addEventListener("dragleave", () => col.classList.remove("drag-over"));
    col.addEventListener("drop", async (e) => {
      e.preventDefault();
      col.classList.remove("drag-over");
      if (!draggedCard) return;

      const oppId = draggedCard.dataset.id;
      const newStage = col.dataset.stage;
      const sourceCol = draggedCard.closest(".board-col");
      if (sourceCol === col) return;

      // Optimistic move: relocate the card immediately, roll back on failure.
      const originalParent = sourceCol;
      col.insertBefore(draggedCard, col.querySelector(".empty") || null);
      updateCounts();

      try {
        const res = await fetch(`/api/opportunities/${oppId}/stage`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": document.querySelector('meta[name="csrf-token"]').content,
          },
          body: JSON.stringify({ new_deal_stage: newStage }),
        });
        if (!res.ok) throw new Error("Move rejected");
      } catch (err) {
        originalParent.appendChild(draggedCard);
        updateCounts();
        alert("Could not move this opportunity. It has been moved back.");
      }
    });
  });

  function updateCounts() {
    board.querySelectorAll(".board-col").forEach((col) => {
      const count = col.querySelectorAll(".board-card").length;
      const countEl = col.querySelector(".count");
      if (countEl) countEl.textContent = count;
    });
  }
})();
