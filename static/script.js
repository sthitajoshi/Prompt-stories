// Prompt Stories - frontend logic.
//
// What this file does:
//   1. Greets the visitor and checks that the story model is ready.
//   2. Waits for the user to submit the form.
//   3. Sends the prompt to the backend (POST /story/stream).
//   4. Shows the title, then the story word by word as the AI writes it.
//   5. Lets the user stop the story at any time.

// Grab the elements from index.html that we need to work with.
const greeting = document.getElementById("greeting");
const notice = document.getElementById("notice");
const form = document.getElementById("story-form");
const promptInput = document.getElementById("prompt-input");
const button = document.getElementById("generate-button");
const loader = document.getElementById("loader");
const loaderText = document.getElementById("loader-text");
const errorBox = document.getElementById("error");
const storyBox = document.getElementById("story");
const storyMeta = document.getElementById("story-meta");
const storyTitle = document.getElementById("story-title");
const storyBody = document.getElementById("story-body");
const copyButton = document.getElementById("copy-button");
const againButton = document.getElementById("again-button");
const stopButtons = document.querySelectorAll(".stop-button");

// Lets the Stop buttons cancel the request that is currently running.
let controller = null;

// Gentle messages shown one after another while waiting for the first words.
const WAITING_MESSAGES = [
  "Gathering the first words…",
  "Imagining the characters…",
  "Painting the scenery…",
  "Almost there, take a breath…",
];
let waitingTimer = null;

// ---------------------------------------------------------------------------
// 1. Greeting
// ---------------------------------------------------------------------------
const hour = new Date().getHours();
if (hour < 12) greeting.textContent = "☀️ Good morning";
else if (hour < 18) greeting.textContent = "🌤️ Good afternoon";
else greeting.textContent = "🌙 Good evening";

// Health check: when the page opens, ask the server whether the story model
// is ready, so a problem shows up before the user writes anything.
async function checkHealth() {
  try {
    const response = await fetch("/health");
    const data = await response.json().catch(() => ({})); // {} if the reply isn't JSON
    if (!data.ok) {
      showNotice(data.error || "The story model isn't ready yet.");
    }
  } catch (error) {
    showNotice("Could not reach the server. Is app.py running?");
  }
}

function showNotice(message) {
  notice.textContent = message;
  notice.hidden = false;
}

checkHealth();

// Clicking an example chip copies its idea into the input box.
document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    promptInput.value = chip.dataset.idea;
    promptInput.focus();
  });
});

// ---------------------------------------------------------------------------
// 2 + 3. Submit the prompt and ask the backend for a story
// ---------------------------------------------------------------------------
form.addEventListener("submit", async (event) => {
  event.preventDefault(); // stop the browser from reloading the page

  const prompt = promptInput.value.trim();
  if (!prompt) {
    showError("Please write a small idea first.");
    return;
  }

  controller = new AbortController();
  setBusy(true);
  let storyText = ""; // everything the AI has written so far

  try {
    const response = await fetch("/story/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt: prompt }),
      signal: controller.signal, // lets the Stop buttons cancel this request
    });

    // Problems found before the story starts (empty prompt, Ollama off)
    // come back as a normal JSON error with an error status code.
    if (!response.ok) {
      const contentType = response.headers.get("content-type") || "";
      const data = contentType.includes("application/json") ? await response.json() : {};
      showError(data.error || `The server had a problem (error ${response.status}). Please try again.`);
      return;
    }

    // 4. The story arrives as a stream of small JSON messages, one per line:
    //    first {"type": "title"}, then many {"type": "text"}, then {"type": "done"}.
    await readMessages(response, (message) => {
      if (message.type === "title") {
        startStory(message.title, prompt);
      } else if (message.type === "text") {
        storyText += message.text;
        showStoryText(storyText);
      } else if (message.type === "done") {
        finishStory(storyText, prompt, false);
      } else if (message.type === "error") {
        showError(message.error);
      }
    });
  } catch (error) {
    if (error.name === "AbortError") {
      // 5. The user pressed Stop. Closing the request also tells the server
      //    (and through it, the AI) to stop writing.
      stopStory(storyText, prompt);
    } else {
      // Otherwise fetch() only fails like this when it can't reach the server at all.
      showError("Could not reach the server. Is app.py running?");
    }
  } finally {
    controller = null;
    setBusy(false);
  }
});

// Both Stop buttons (under the orb, and under the story) cancel the request.
stopButtons.forEach((stopButton) => {
  stopButton.addEventListener("click", () => {
    if (controller) controller.abort();
  });
});

// Read a streamed reply line by line. Each complete line is one JSON message.
// Pieces of the reply can end in the middle of a line, so we keep the
// unfinished part in `buffer` until the rest of it arrives.
async function readMessages(response, onMessage) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop(); // the last piece may be an unfinished line

    for (const line of lines) {
      if (line.trim()) onMessage(JSON.parse(line));
    }
  }
}

// Turn the "busy" state on or off. While busy, the button is disabled and
// the breathing orb shows until the title arrives.
function setBusy(isBusy) {
  button.disabled = isBusy;
  button.textContent = isBusy ? "Writing…" : "Write my story";

  if (isBusy) {
    errorBox.hidden = true;
    storyBox.hidden = true;
    showLoader();
  } else {
    hideLoader();
  }
}

function showLoader() {
  loader.hidden = false;
  // Change the waiting message every 4 seconds.
  let index = 0;
  loaderText.textContent = WAITING_MESSAGES[0];
  waitingTimer = setInterval(() => {
    index = (index + 1) % WAITING_MESSAGES.length;
    loaderText.textContent = WAITING_MESSAGES[index];
  }, 4000);
}

function hideLoader() {
  loader.hidden = true;
  clearInterval(waitingTimer);
}

// ---------------------------------------------------------------------------
// 4. Show the story as it is written
// ---------------------------------------------------------------------------
// The title has arrived: swap the orb for the story card.
function startStory(title, prompt) {
  hideLoader();
  storyMeta.textContent = `Writing… · from “${prompt}”`;
  storyTitle.textContent = title;
  storyBody.innerHTML = ""; // clear the previous story (safe: no LLM text here)
  storyBox.classList.add("writing"); // shows the blinking cursor (see style.css)
  storyBox.hidden = false;
  storyBox.scrollIntoView({ behavior: "smooth", block: "start" });
}

// Show the story so far. This runs again every time new words arrive.
// Each paragraph gets its own <p>, and new paragraphs are added as they begin.
// We always use textContent (never innerHTML) so text from the LLM is shown
// as plain text and can never run as code on the page.
function showStoryText(text) {
  const paragraphs = text.split(/\n\s*\n/); // a blank line separates paragraphs

  paragraphs.forEach((paragraphText, i) => {
    let p = storyBody.children[i];
    if (!p) {
      p = document.createElement("p");
      storyBody.appendChild(p);
    }
    p.textContent = paragraphText.trim();
  });
}

// The story is complete (or was stopped): remove the cursor and update the line above the title.
function finishStory(text, prompt, stoppedEarly) {
  storyBox.classList.remove("writing");
  notice.hidden = true; // a story arrived, so the model is clearly working now

  if (stoppedEarly) {
    storyMeta.textContent = `Stopped early · from “${prompt}”`;
  } else {
    const wordCount = text.trim().split(/\s+/).length;
    const minutes = Math.max(1, Math.round(wordCount / 200));
    storyMeta.textContent = `${minutes} min read · from “${prompt}”`;
  }
}

// The user pressed Stop. Keep whatever was already written; if nothing was
// written yet, quietly go back to the start.
function stopStory(text, prompt) {
  if (text.trim()) {
    finishStory(text, prompt, true);
  } else {
    storyBox.hidden = true;
    storyBox.classList.remove("writing");
    promptInput.focus();
  }
}

// Show an error message.
function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
  storyBox.hidden = true;
  storyBox.classList.remove("writing");
}

// "Copy story" button: copies the title and text to the clipboard.
copyButton.addEventListener("click", async () => {
  const text = storyTitle.textContent + "\n\n" + storyBody.innerText;
  await navigator.clipboard.writeText(text);
  copyButton.textContent = "Copied ✓";
  setTimeout(() => (copyButton.textContent = "Copy story"), 2000);
});

// "Write another" button: go back to the top and start fresh.
againButton.addEventListener("click", () => {
  promptInput.value = "";
  window.scrollTo({ top: 0, behavior: "smooth" });
  promptInput.focus({ preventScroll: true });
});
