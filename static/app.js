const state = {
  token: localStorage.getItem("blog_token") || "",
  user: null,
  posts: [],
  editingPostId: null,
  search: "",
};

const accountPanel = document.querySelector("#accountPanel");
const postForm = document.querySelector("#postForm");
const postTitle = document.querySelector("#postTitle");
const postContent = document.querySelector("#postContent");
const postSubmitBtn = document.querySelector("#postSubmitBtn");
const cancelEditBtn = document.querySelector("#cancelEditBtn");
const formHeading = document.querySelector("#formHeading");
const postsEl = document.querySelector("#posts");
const messageEl = document.querySelector("#message");
const searchInput = document.querySelector("#searchInput");

function formatDate(seconds) {
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(seconds * 1000));
}

function setMessage(text, type = "info") {
  messageEl.textContent = text;
  messageEl.dataset.type = type;
  messageEl.classList.toggle("visible", Boolean(text));
  if (text) setTimeout(() => messageEl.classList.remove("visible"), 4200);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}),
      ...(options.headers || {}),
    },
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "Request failed");
  return payload;
}

function saveSession(token, user) {
  state.token = token;
  state.user = user;
  localStorage.setItem("blog_token", token);
  renderAccount();
  renderPosts();
}

function clearSession() {
  state.token = "";
  state.user = null;
  localStorage.removeItem("blog_token");
  resetEditor();
  renderAccount();
  renderPosts();
}

function renderAccount() {
  if (!state.user) {
    const template = document.querySelector("#authTemplate");
    accountPanel.replaceChildren(template.content.cloneNode(true));
    accountPanel.querySelector("#authForm").addEventListener("submit", handleAuth);
    return;
  }

  const wrapper = document.createElement("div");
  wrapper.className = "user-chip";
  wrapper.innerHTML = `
    <span class="avatar">${state.user.username.slice(0, 1).toUpperCase()}</span>
    <span>${escapeHtml(state.user.username)}</span>
    <button class="secondary" type="button">Log out</button>
  `;
  wrapper.querySelector("button").addEventListener("click", async () => {
    try {
      await api("/api/logout", { method: "POST" });
    } finally {
      clearSession();
      setMessage("Logged out");
    }
  });
  accountPanel.replaceChildren(wrapper);
}

async function handleAuth(event) {
  event.preventDefault();
  const submitter = event.submitter;
  const data = Object.fromEntries(new FormData(event.currentTarget));
  const path = submitter.value === "register" ? "/api/register" : "/api/login";
  try {
    const payload = await api(path, {
      method: "POST",
      body: JSON.stringify({ username: data.username, password: data.password }),
    });
    saveSession(payload.token, payload.user);
    setMessage(submitter.value === "register" ? "Account created" : "Welcome back");
    event.currentTarget.reset();
  } catch (error) {
    setMessage(error.message, "error");
  }
}

async function loadMe() {
  if (!state.token) {
    renderAccount();
    return;
  }
  try {
    const payload = await api("/api/me");
    state.user = payload.user;
    if (!state.user) clearSession();
  } catch {
    clearSession();
  }
  renderAccount();
}

async function loadPosts() {
  const query = state.search ? `?q=${encodeURIComponent(state.search)}` : "";
  try {
    const payload = await api(`/api/posts${query}`);
    state.posts = payload.posts;
    renderPosts();
  } catch (error) {
    setMessage(error.message, "error");
  }
}

function renderPosts() {
  if (!state.posts.length) {
    postsEl.innerHTML = `<div class="empty">No posts yet. Start the conversation with the editor on the left.</div>`;
    return;
  }

  postsEl.replaceChildren(...state.posts.map(renderPost));
}

function renderPost(post) {
  const article = document.createElement("article");
  article.className = "post";
  const canEdit = state.user && state.user.id === post.author_id;
  article.innerHTML = `
    <div class="post-head">
      <div>
        <h3>${escapeHtml(post.title)}</h3>
        <p>By ${escapeHtml(post.author)} · ${formatDate(post.updated_at)}</p>
      </div>
      ${canEdit ? `
        <div class="actions">
          <button class="secondary" data-action="edit" type="button">Edit</button>
          <button class="danger" data-action="delete" type="button">Delete</button>
        </div>
      ` : ""}
    </div>
    <p class="body">${escapeHtml(post.content)}</p>
    <div class="comments">
      <h4>${post.comments.length} ${post.comments.length === 1 ? "comment" : "comments"}</h4>
      <div class="comment-list">
        ${post.comments.map(comment => `
          <div class="comment">
            <strong>${escapeHtml(comment.author)}</strong>
            <span>${formatDate(comment.created_at)}</span>
            <p>${escapeHtml(comment.content)}</p>
          </div>
        `).join("")}
      </div>
      ${state.user ? `
        <form class="comment-form" data-post-id="${post.id}">
          <input name="content" autocomplete="off" placeholder="Add a thoughtful comment">
          <button class="secondary" type="submit">Comment</button>
        </form>
      ` : `<p class="login-note">Log in to join the discussion.</p>`}
    </div>
  `;

  article.querySelector("[data-action='edit']")?.addEventListener("click", () => startEdit(post));
  article.querySelector("[data-action='delete']")?.addEventListener("click", () => deletePost(post.id));
  article.querySelector(".comment-form")?.addEventListener("submit", createComment);
  return article;
}

async function handlePostSubmit(event) {
  event.preventDefault();
  if (!state.user) {
    setMessage("Create an account or log in before publishing", "error");
    return;
  }

  const payload = {
    title: postTitle.value,
    content: postContent.value,
  };
  const editing = state.editingPostId;
  try {
    await api(editing ? `/api/posts/${editing}` : "/api/posts", {
      method: editing ? "PUT" : "POST",
      body: JSON.stringify(payload),
    });
    resetEditor();
    await loadPosts();
    setMessage(editing ? "Post updated" : "Post published");
  } catch (error) {
    setMessage(error.message, "error");
  }
}

function startEdit(post) {
  state.editingPostId = post.id;
  postTitle.value = post.title;
  postContent.value = post.content;
  formHeading.textContent = "Edit post";
  postSubmitBtn.textContent = "Save changes";
  cancelEditBtn.classList.remove("hidden");
  postTitle.focus();
}

function resetEditor() {
  state.editingPostId = null;
  postForm.reset();
  formHeading.textContent = "New post";
  postSubmitBtn.textContent = "Publish post";
  cancelEditBtn.classList.add("hidden");
}

async function deletePost(postId) {
  if (!confirm("Delete this post and its comments?")) return;
  try {
    await api(`/api/posts/${postId}`, { method: "DELETE" });
    await loadPosts();
    setMessage("Post deleted");
  } catch (error) {
    setMessage(error.message, "error");
  }
}

async function createComment(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const content = new FormData(form).get("content");
  try {
    await api(`/api/posts/${form.dataset.postId}/comments`, {
      method: "POST",
      body: JSON.stringify({ content }),
    });
    form.reset();
    await loadPosts();
  } catch (error) {
    setMessage(error.message, "error");
  }
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

let searchTimer;
searchInput.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.search = searchInput.value.trim();
    loadPosts();
  }, 200);
});

postForm.addEventListener("submit", handlePostSubmit);
cancelEditBtn.addEventListener("click", resetEditor);

loadMe().then(loadPosts);
