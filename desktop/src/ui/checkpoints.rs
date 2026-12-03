//! Checkpoint browsing and revision-bound restore using the server's comparison.
use super::{
    App,
    browser::{Row, Screen, row, text},
    dialogs::{Request, TextAction},
};
use chatgrid::session::SessionState;
use chrono::{DateTime, Local};
use serde_json::{Value, json};

#[derive(Clone, Debug, PartialEq)]
pub(super) enum Page {
    Home,
    List {
        page: u64,
        entries: Vec<Value>,
        navigation: Vec<Value>,
    },
    Preview {
        list: Box<Page>,
        preview: Value,
    },
    Confirm {
        parent: Box<Page>,
    },
}

pub(super) struct Pending {
    id: String,
    action: &'static str,
    generation: u64,
}

fn controls(state: &SessionState) -> &Value {
    state
        .welcome
        .as_ref()
        .map(|welcome| &welcome["uiDefinitions"]["checkpointUi"])
        .unwrap_or(&Value::Null)
}

fn allowed(state: &SessionState, action: &str) -> bool {
    controls(state)["allowedActions"]
        .as_array()
        .is_some_and(|actions| actions.iter().any(|entry| entry == action))
}

fn projected_rows(value: &Value) -> Vec<Row> {
    value
        .as_array()
        .map(|rows| {
            rows.iter()
                .map(|entry| {
                    row(
                        text(entry, "id"),
                        text(entry, "label"),
                        text(entry, "tooltip"),
                    )
                })
                .collect()
        })
        .unwrap_or_default()
}

fn label(entry: &Value) -> String {
    let mut parts = vec![text(entry, "displayName").to_owned()];
    if let Some(time) = entry["createdAt"]
        .as_i64()
        .and_then(DateTime::from_timestamp_millis)
    {
        parts.push(
            time.with_timezone(&Local)
                .format("%b %e, %Y %H:%M:%S %:z")
                .to_string(),
        );
    }
    parts.push(text(entry, "countsText").to_owned());
    parts.join(", ")
}

fn summary(preview: &Value) -> String {
    format!(
        "{}. {}",
        label(&preview["checkpoint"]),
        text(preview, "summary")
    )
}

impl Page {
    pub(super) fn title<'a>(&self, state: &'a SessionState) -> &'a str {
        text(
            controls(state),
            match self {
                Self::Home => "title",
                Self::List { .. } => "listTitle",
                Self::Preview { .. } => "previewTitle",
                Self::Confirm { .. } => "confirmTitle",
            },
        )
    }

    pub(super) fn rows(&self, state: &SessionState) -> Vec<Row> {
        let mut rows = Vec::new();
        match self {
            Self::Home => rows = projected_rows(&controls(state)["homeRows"]),
            Self::List {
                entries,
                navigation,
                ..
            } if allowed(state, "list") => {
                for entry in entries {
                    rows.push(row(text(entry, "id"), label(entry), text(entry, "tooltip")));
                }
                rows.extend(projected_rows(&Value::Array(navigation.clone())));
            }
            Self::Preview { preview, .. } if allowed(state, "preview") => {
                rows = projected_rows(&preview["rows"]);
                rows.retain(|row| row.id != "restore" || allowed(state, "restore"));
                if let Some(row) = rows.iter_mut().find(|row| row.id == "summary") {
                    row.tooltip = summary(preview);
                }
            }
            Self::Confirm { parent } if allowed(state, "restore") => {
                if let Self::Preview { preview, .. } = parent.as_ref() {
                    rows = projected_rows(&preview["confirmationRows"]);
                }
            }
            _ => {}
        }
        rows
    }
}

impl App {
    pub(super) fn checkpoint_world_restored(&mut self) {
        if self
            .checkpoint_request
            .as_ref()
            .is_none_or(|request| request.action != "restore")
        {
            self.checkpoint_request = None;
        }
        if matches!(self.screen, Screen::Checkpoints(_)) {
            self.close_screen();
        }
    }

    fn checkpoint_request(&mut self, action: &'static str, mut packet: Value) {
        let id = self.next_request_id("checkpoint");
        packet["type"] = json!("checkpoint_action");
        packet["action"] = json!(action);
        packet["requestId"] = json!(id);
        if self.send(packet) {
            self.checkpoint_request = Some(Pending {
                id,
                action,
                generation: self.world_generation,
            });
        }
    }

    pub(super) fn capture_checkpoint(&mut self, name: String) {
        if matches!(self.screen, Screen::Checkpoints(Page::Home)) && allowed(&self.state, "capture")
        {
            self.checkpoint_request("capture", json!({"label":name.trim()}));
        }
    }

    pub(super) fn checkpoint_select(&mut self, page: Page, id: &str) {
        if self
            .checkpoint_request
            .as_ref()
            .is_some_and(|p| p.generation == self.world_generation)
            || !page.rows(&self.state).iter().any(|row| row.id == id)
        {
            return;
        }
        match (page, id) {
            (Page::Home, "save") => self.request_dialog(Request::Text {
                title: text(&controls(&self.state)["labelField"], "title").into(),
                label: text(&controls(&self.state)["labelField"], "label").into(),
                initial: String::new(),
                maximum: controls(&self.state)["labelField"]["maxLength"]
                    .as_u64()
                    .unwrap_or_default() as usize,
                controls: None,
                action: TextAction::CheckpointLabel,
            }),
            (Page::Home, "browse") => self.checkpoint_request("list", json!({"page":0})),
            (Page::List { page, .. }, "previous") => {
                self.checkpoint_request("list", json!({"page":page.saturating_sub(1)}))
            }
            (Page::List { page, .. }, "next") => {
                self.checkpoint_request("list", json!({"page":page+1}))
            }
            (Page::List { .. }, "empty") => {}
            (Page::List { .. }, id) => {
                self.checkpoint_request("preview", json!({"checkpointId":id}))
            }
            (Page::Preview { preview, .. }, "summary") => self.say(&summary(&preview), true),
            (Page::Preview { list, preview }, "restore") => {
                let prompt = format!(
                    "{} {}",
                    text(&preview, "confirmationPrompt"),
                    summary(&preview)
                );
                self.open_screen(Screen::Checkpoints(Page::Confirm {
                    parent: Box::new(Page::Preview { list, preview }),
                }));
                self.say(&prompt, true);
            }
            (page @ Page::Confirm { .. }, "no") => self.checkpoint_back(page),
            (Page::Confirm { parent }, "yes") => {
                if let Page::Preview { preview, .. } = parent.as_ref() {
                    let packet = json!({"worldRevision":preview["worldRevision"],"checkpointId":preview["checkpoint"]["id"]});
                    self.open_screen(Screen::Checkpoints(*parent));
                    self.checkpoint_request("restore", packet);
                }
            }
            _ => {}
        }
    }

    pub(super) fn checkpoint_back(&mut self, page: Page) {
        self.checkpoint_request = None;
        let (screen, key) = match page {
            Page::Home => (Screen::Builder, "checkpoints".to_owned()),
            Page::List { .. } => (Screen::Checkpoints(Page::Home), "browse".to_owned()),
            Page::Preview { list, preview } => (
                Screen::Checkpoints(*list),
                text(&preview["checkpoint"], "id").to_owned(),
            ),
            Page::Confirm { parent } => (Screen::Checkpoints(*parent), "restore".to_owned()),
        };
        self.open_screen_at(screen, quiet_list::Select::Key(key));
    }

    pub(super) fn checkpoint_result(&mut self, packet: &Value) -> bool {
        if packet["type"] != "checkpoint_result" {
            return false;
        }
        let Some(request) = &self.checkpoint_request else {
            return true;
        };
        if packet["requestId"] != request.id || packet["action"] != request.action {
            return true;
        }
        let request = self.checkpoint_request.take().unwrap();
        if request.generation != self.world_generation {
            if request.action == "restore"
                && request.generation.wrapping_add(1) == self.world_generation
                && packet["ok"] == true
            {
                self.say(text(packet, "message"), true);
            }
            return true;
        }
        if packet["ui"].is_object()
            && let Some(welcome) = self.state.welcome.as_mut()
        {
            welcome["uiDefinitions"]["checkpointUi"] = packet["ui"].clone();
        }
        let Screen::Checkpoints(page) = self.screen.clone() else {
            return true;
        };
        if page.rows(&self.state).is_empty() {
            self.close_screen();
            if packet["ok"] != true {
                self.say(text(packet, "message"), true);
            }
            return true;
        }
        if let Some(preview) = packet.get("preview").filter(|p| p.is_object()) {
            let list = match page {
                list @ Page::List { .. } => Box::new(list),
                Page::Preview { list, .. } => list,
                _ => return true,
            };
            self.open_screen(Screen::Checkpoints(Page::Preview {
                list,
                preview: preview.clone(),
            }));
            self.say(&summary(preview), true);
        } else if packet["ok"] == true && request.action == "list" {
            self.open_screen(Screen::Checkpoints(Page::List {
                page: packet["page"].as_u64().unwrap_or_default(),
                entries: packet["checkpoints"]
                    .as_array()
                    .cloned()
                    .unwrap_or_default(),
                navigation: packet["navigationRows"]
                    .as_array()
                    .cloned()
                    .unwrap_or_default(),
            }));
        } else if request.action == "restore" && packet["ok"] == true {
            self.close_screen();
        }
        if request.action == "capture" || request.action == "restore" || packet["ok"] != true {
            self.say(text(packet, "message"), true);
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn checkpoint_rows_follow_grid_choices_and_confirm_defaults_to_keep() {
        let mut state = SessionState::default();
        assert!(Page::Home.rows(&state).is_empty());
        state.welcome = Some(json!({"uiDefinitions":{"checkpointUi":{
            "allowedActions":["list","preview"],
            "homeRows":[{"id":"browse","label":"Grid archives","tooltip":"Grid-provided help"}],
            "labelField":{"maxLength":17}
        }}}));
        assert_eq!(Page::Home.rows(&state)[0].label, "Grid archives");
        let preview = Page::Preview {
            list: Box::new(Page::Home),
            preview: json!({"checkpoint":{"displayName":"Island","countsText":"2 walls"},"summary":"Guests may move.",
                "rows":[{"id":"summary","label":"Grid comparison"},{"id":"restore","label":"Restore grid"}],
                "confirmationRows":[{"id":"no","label":"Keep grid"},{"id":"yes","label":"Restore grid"}]
            }),
        };
        let rows = preview.rows(&state);
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].id, "summary");
        assert_eq!(rows[0].label, "Grid comparison");
        assert!(rows[0].tooltip.contains("Guests may move."));
        let confirm = Page::Confirm {
            parent: Box::new(preview),
        };
        assert!(confirm.rows(&state).is_empty());
        state.welcome.as_mut().unwrap()["uiDefinitions"]["checkpointUi"]["allowedActions"] =
            json!(["list", "preview", "restore"]);
        assert_eq!(confirm.rows(&state)[0].id, "no");
        assert_eq!(confirm.rows(&state)[0].label, "Keep grid");
        let list = Page::List {
            page: 0,
            entries: vec![],
            navigation: vec![
                json!({"id":"next","label":"Grid next batch","tooltip":"Size comes from grid"}),
            ],
        };
        assert_eq!(list.rows(&state)[0].label, "Grid next batch");
    }
}
