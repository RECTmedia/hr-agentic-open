
export type Json = string | number | boolean | null | { [key: string]: Json | undefined } | Json[]

export type Database = {
  
  "graphql_public": {
          Tables: {
            [_ in never]: never
          }
          Views: {
            [_ in never]: never
          }
          Functions: {
            "graphql":
{ Args: { "extensions"?: Json,"operationName"?: string,"query"?: string,"variables"?: Json }; Returns: Json
                           }
          }
          Enums: {
            [_ in never]: never
          }
          CompositeTypes: {
            [_ in never]: never
          }
        },"public": {
          Tables: {
            "agent_runs": {
                  Row: {
                    "error": string | null,"finished_at": string | null,"run_date": string,"started_at": string,"status": string,"summary": string | null,"tokens_in": number,"tokens_out": number,"tool_calls": number
                  }
                  ComputedFields: never
                  Insert: {
                    "error"?: string | null,"finished_at"?: string | null,"run_date": string,"started_at"?: string,"status"?: string,"summary"?: string | null,"tokens_in"?: number,"tokens_out"?: number,"tool_calls"?: number
                  }
                  Update: {
                    "error"?: string | null,"finished_at"?: string | null,"run_date"?: string,"started_at"?: string,"status"?: string,"summary"?: string | null,"tokens_in"?: number,"tokens_out"?: number,"tool_calls"?: number
                  }
                  Relationships: [
                    
                  ]
                },"ai_runs": {
                  Row: {
                    "application_id": string | null,"at": string | null,"cost_usd": number | null,"error": string | null,"id": number,"input_tokens": number | null,"job_id": string | null,"model": string,"ok": boolean,"output": Json | null,"output_tokens": number | null,"step": string
                  }
                  ComputedFields: never
                  Insert: {
                    "application_id"?: string | null,"at"?: string | null,"cost_usd"?: number | null,"error"?: string | null,"id"?: number,"input_tokens"?: number | null,"job_id"?: string | null,"model": string,"ok": boolean,"output"?: Json | null,"output_tokens"?: number | null,"step": string
                  }
                  Update: {
                    "application_id"?: string | null,"at"?: string | null,"cost_usd"?: number | null,"error"?: string | null,"id"?: number,"input_tokens"?: number | null,"job_id"?: string | null,"model"?: string,"ok"?: boolean,"output"?: Json | null,"output_tokens"?: number | null,"step"?: string
                  }
                  Relationships: [
                    
                  ]
                },"applications": {
                  Row: {
                    "ai_error": string | null,"brief": Json | null,"brief_error": string | null,"candidate_id": string | null,"checklist_version": number | null,"consent_at": string | null,"contact_override": Json | null,"contact_state": string | null,"created_at": string | null,"decision_note": string | null,"cv_filename": string,"cv_mime": string,"cv_path": string,"experience_score": number | null,"eligibility": string | null,"external_id": string | null,"id": string,"job_id": string,"lane": string | null,"lane_reasons": Json | null,"overall_score": number | null,"potential": string | null,"ready_at": string | null,"ready_by": string | null,"recommendation": string | null,"rejection_sent_at": string | null,"screen": Json | null,"skills_score": number | null,"source": string,"stage": string,"updated_at": string | null,"weight_coverage": number | null
                  }
                  ComputedFields: never
                  Insert: {
                    "ai_error"?: string | null,"brief"?: Json | null,"brief_error"?: string | null,"candidate_id"?: string | null,"checklist_version"?: number | null,"consent_at"?: string | null,"contact_override"?: Json | null,"contact_state"?: string | null,"created_at"?: string | null,"decision_note"?: string | null,"cv_filename": string,"cv_mime": string,"cv_path": string,"experience_score"?: number | null,"eligibility"?: string | null,"external_id"?: string | null,"id"?: string,"job_id": string,"lane"?: string | null,"lane_reasons"?: Json | null,"overall_score"?: number | null,"potential"?: string | null,"ready_at"?: string | null,"ready_by"?: string | null,"recommendation"?: string | null,"rejection_sent_at"?: string | null,"screen"?: Json | null,"skills_score"?: number | null,"source"?: string,"stage": string,"updated_at"?: string | null,"weight_coverage"?: number | null
                  }
                  Update: {
                    "ai_error"?: string | null,"brief"?: Json | null,"brief_error"?: string | null,"candidate_id"?: string | null,"checklist_version"?: number | null,"consent_at"?: string | null,"contact_override"?: Json | null,"contact_state"?: string | null,"created_at"?: string | null,"decision_note"?: string | null,"cv_filename"?: string,"cv_mime"?: string,"cv_path"?: string,"experience_score"?: number | null,"eligibility"?: string | null,"external_id"?: string | null,"id"?: string,"job_id"?: string,"lane"?: string | null,"lane_reasons"?: Json | null,"overall_score"?: number | null,"potential"?: string | null,"ready_at"?: string | null,"ready_by"?: string | null,"recommendation"?: string | null,"rejection_sent_at"?: string | null,"screen"?: Json | null,"skills_score"?: number | null,"source"?: string,"stage"?: string,"updated_at"?: string | null,"weight_coverage"?: number | null
                  }
                  Relationships: [
                    {
      foreignKeyName: "applications_candidate_id_fkey"
      columns: ["candidate_id"]
isOneToOne: false
      referencedRelation: "candidates"
      referencedColumns: ["id"]
    },{
      foreignKeyName: "applications_job_id_fkey"
      columns: ["job_id"]
isOneToOne: false
      referencedRelation: "jobs"
      referencedColumns: ["id"]
    }
                  ]
                },"calcom_events": {
                  Row: {
                    "application_id": string | null,"body_sha256": string,"id": string,"payload": NonNullable<Json>,"received_at": string | null,"result": string | null,"trigger": string | null
                  }
                  ComputedFields: never
                  Insert: {
                    "application_id"?: string | null,"body_sha256": string,"id"?: string,"payload": NonNullable<Json>,"received_at"?: string | null,"result"?: string | null,"trigger"?: string | null
                  }
                  Update: {
                    "application_id"?: string | null,"body_sha256"?: string,"id"?: string,"payload"?: NonNullable<Json>,"received_at"?: string | null,"result"?: string | null,"trigger"?: string | null
                  }
                  Relationships: [
                    
                  ]
                },"candidates": {
                  Row: {
                    "agent_fallback_at": string | null,"conversation": string,"created_at": string | null,"email": string | null,"hr_notified_at": string | null,"hr_offer_at": string | null,"hr_offer_reason": string | null,"hr_reason": string | null,"hr_replied_at": string | null,"hr_since": string | null,"id": string,"last_in_at": string | null,"name": string | null,"opted_out_at": string | null,"phone": string | null,"phone_e164": string | null,"profile": Json | null
                  }
                  ComputedFields: never
                  Insert: {
                    "agent_fallback_at"?: string | null,"conversation"?: string,"created_at"?: string | null,"email"?: string | null,"hr_notified_at"?: string | null,"hr_offer_at"?: string | null,"hr_offer_reason"?: string | null,"hr_reason"?: string | null,"hr_replied_at"?: string | null,"hr_since"?: string | null,"id"?: string,"last_in_at"?: string | null,"name"?: string | null,"opted_out_at"?: string | null,"phone"?: string | null,"phone_e164"?: string | null,"profile"?: Json | null
                  }
                  Update: {
                    "agent_fallback_at"?: string | null,"conversation"?: string,"created_at"?: string | null,"email"?: string | null,"hr_notified_at"?: string | null,"hr_offer_at"?: string | null,"hr_offer_reason"?: string | null,"hr_reason"?: string | null,"hr_replied_at"?: string | null,"hr_since"?: string | null,"id"?: string,"last_in_at"?: string | null,"name"?: string | null,"opted_out_at"?: string | null,"phone"?: string | null,"phone_e164"?: string | null,"profile"?: Json | null
                  }
                  Relationships: [
                    
                  ]
                },"chat_sessions": {
                  Row: {
                    "created_at": string | null,"id": string,"title": string | null,"updated_at": string | null,"user_id": string
                  }
                  ComputedFields: never
                  Insert: {
                    "created_at"?: string | null,"id"?: string,"title"?: string | null,"updated_at"?: string | null,"user_id": string
                  }
                  Update: {
                    "created_at"?: string | null,"id"?: string,"title"?: string | null,"updated_at"?: string | null,"user_id"?: string
                  }
                  Relationships: [
                    {
      foreignKeyName: "chat_sessions_user_id_fkey"
      columns: ["user_id"]
isOneToOne: false
      referencedRelation: "profiles"
      referencedColumns: ["id"]
    }
                  ]
                },"checkpoint_blobs": {
                  Row: {
                    "blob": string | null,"channel": string,"checkpoint_ns": string,"thread_id": string,"type": string,"version": string
                  }
                  ComputedFields: never
                  Insert: {
                    "blob"?: string | null,"channel": string,"checkpoint_ns"?: string,"thread_id": string,"type": string,"version": string
                  }
                  Update: {
                    "blob"?: string | null,"channel"?: string,"checkpoint_ns"?: string,"thread_id"?: string,"type"?: string,"version"?: string
                  }
                  Relationships: [
                    
                  ]
                },"checkpoint_migrations": {
                  Row: {
                    "v": number
                  }
                  ComputedFields: never
                  Insert: {
                    "v": number
                  }
                  Update: {
                    "v"?: number
                  }
                  Relationships: [
                    
                  ]
                },"checkpoint_writes": {
                  Row: {
                    "blob": string,"channel": string,"checkpoint_id": string,"checkpoint_ns": string,"idx": number,"task_id": string,"task_path": string,"thread_id": string,"type": string | null
                  }
                  ComputedFields: never
                  Insert: {
                    "blob": string,"channel": string,"checkpoint_id": string,"checkpoint_ns"?: string,"idx": number,"task_id": string,"task_path"?: string,"thread_id": string,"type"?: string | null
                  }
                  Update: {
                    "blob"?: string,"channel"?: string,"checkpoint_id"?: string,"checkpoint_ns"?: string,"idx"?: number,"task_id"?: string,"task_path"?: string,"thread_id"?: string,"type"?: string | null
                  }
                  Relationships: [
                    
                  ]
                },"checkpoints": {
                  Row: {
                    "checkpoint": NonNullable<Json>,"checkpoint_id": string,"checkpoint_ns": string,"metadata": NonNullable<Json>,"parent_checkpoint_id": string | null,"thread_id": string,"type": string | null
                  }
                  ComputedFields: never
                  Insert: {
                    "checkpoint": NonNullable<Json>,"checkpoint_id": string,"checkpoint_ns"?: string,"metadata"?: NonNullable<Json>,"parent_checkpoint_id"?: string | null,"thread_id": string,"type"?: string | null
                  }
                  Update: {
                    "checkpoint"?: NonNullable<Json>,"checkpoint_id"?: string,"checkpoint_ns"?: string,"metadata"?: NonNullable<Json>,"parent_checkpoint_id"?: string | null,"thread_id"?: string,"type"?: string | null
                  }
                  Relationships: [
                    
                  ]
                },"confirmations": {
                  Row: {
                    "application_id": string,"availability": (string)[] | null,"channel": string,"conflicts": Json | null,"domicile": string | null,"expires_at": string,"id": string,"interest": boolean | null,"note": string | null,"responded_at": string | null,"salary_kind": string | null,"salary_max": number | null,"salary_min": number | null,"salary_raw": string | null,"send_after": string | null,"sent_at": string | null,"start_date_text": string | null,"token_hash": string,"updated_at": string,"wants_hr": boolean | null
                  }
                  ComputedFields: never
                  Insert: {
                    "application_id": string,"availability"?: (string)[] | null,"channel"?: string,"conflicts"?: Json | null,"domicile"?: string | null,"expires_at": string,"id"?: string,"interest"?: boolean | null,"note"?: string | null,"responded_at"?: string | null,"salary_kind"?: string | null,"salary_max"?: number | null,"salary_min"?: number | null,"salary_raw"?: string | null,"send_after"?: string | null,"sent_at"?: string | null,"start_date_text"?: string | null,"token_hash": string,"updated_at"?: string,"wants_hr"?: boolean | null
                  }
                  Update: {
                    "application_id"?: string,"availability"?: (string)[] | null,"channel"?: string,"conflicts"?: Json | null,"domicile"?: string | null,"expires_at"?: string,"id"?: string,"interest"?: boolean | null,"note"?: string | null,"responded_at"?: string | null,"salary_kind"?: string | null,"salary_max"?: number | null,"salary_min"?: number | null,"salary_raw"?: string | null,"send_after"?: string | null,"sent_at"?: string | null,"start_date_text"?: string | null,"token_hash"?: string,"updated_at"?: string,"wants_hr"?: boolean | null
                  }
                  Relationships: [
                    {
      foreignKeyName: "confirmations_application_id_fkey"
      columns: ["application_id"]
isOneToOne: true
      referencedRelation: "applications"
      referencedColumns: ["id"]
    }
                  ]
                },"daily_emails": {
                  Row: {
                    "error": string | null,"finished_at": string | null,"recipients": number | null,"run_date": string,"started_at": string,"status": string
                  }
                  ComputedFields: never
                  Insert: {
                    "error"?: string | null,"finished_at"?: string | null,"recipients"?: number | null,"run_date": string,"started_at"?: string,"status"?: string
                  }
                  Update: {
                    "error"?: string | null,"finished_at"?: string | null,"recipients"?: number | null,"run_date"?: string,"started_at"?: string,"status"?: string
                  }
                  Relationships: [
                    
                  ]
                },"interviews": {
                  Row: {
                    "application_id": string,"calcom_uid": string,"created_at": string | null,"end_at": string | null,"id": string,"meeting_url": string | null,"notes": string | null,"start_at": string,"status": string,"updated_at": string | null
                  }
                  ComputedFields: never
                  Insert: {
                    "application_id": string,"calcom_uid": string,"created_at"?: string | null,"end_at"?: string | null,"id"?: string,"meeting_url"?: string | null,"notes"?: string | null,"start_at": string,"status"?: string,"updated_at"?: string | null
                  }
                  Update: {
                    "application_id"?: string,"calcom_uid"?: string,"created_at"?: string | null,"end_at"?: string | null,"id"?: string,"meeting_url"?: string | null,"notes"?: string | null,"start_at"?: string,"status"?: string,"updated_at"?: string | null
                  }
                  Relationships: [
                    {
      foreignKeyName: "interviews_application_id_fkey"
      columns: ["application_id"]
isOneToOne: false
      referencedRelation: "applications"
      referencedColumns: ["id"]
    }
                  ]
                },"jobs": {
                  Row: {
                    "auto_advance": boolean,"auto_level": string,"checklist": Json | null,"checklist_version": number,"contact_min_coverage": number,"contact_min_score": number,"created_at": string | null,"created_by": string | null,"external_ref": string | null,"id": string,"interview_link": string | null,"kualifikasi": string,"location": string | null,"locked_at": string | null,"meeting_link": string | null,"persona": string,"salary_max": number | null,"salary_min": number | null,"seniority": string | null,"show_salary": boolean,"status": string,"title": string,"work_schedule": string | null,"weights": Json | null
                  }
                  ComputedFields: never
                  Insert: {
                    "auto_advance"?: boolean,"auto_level"?: string,"checklist"?: Json | null,"checklist_version"?: number,"contact_min_coverage"?: number,"contact_min_score"?: number,"created_at"?: string | null,"created_by"?: string | null,"external_ref"?: string | null,"id"?: string,"interview_link"?: string | null,"kualifikasi": string,"location"?: string | null,"locked_at"?: string | null,"meeting_link"?: string | null,"persona": string,"salary_max"?: number | null,"salary_min"?: number | null,"seniority"?: string | null,"show_salary"?: boolean,"status"?: string,"title": string,"work_schedule"?: string | null,"weights"?: Json | null
                  }
                  Update: {
                    "auto_advance"?: boolean,"auto_level"?: string,"checklist"?: Json | null,"checklist_version"?: number,"contact_min_coverage"?: number,"contact_min_score"?: number,"created_at"?: string | null,"created_by"?: string | null,"external_ref"?: string | null,"id"?: string,"interview_link"?: string | null,"kualifikasi"?: string,"location"?: string | null,"locked_at"?: string | null,"meeting_link"?: string | null,"persona"?: string,"salary_max"?: number | null,"salary_min"?: number | null,"seniority"?: string | null,"show_salary"?: boolean,"status"?: string,"title"?: string,"work_schedule"?: string | null,"weights"?: Json | null
                  }
                  Relationships: [
                    {
      foreignKeyName: "jobs_created_by_fkey"
      columns: ["created_by"]
isOneToOne: false
      referencedRelation: "profiles"
      referencedColumns: ["id"]
    }
                  ]
                },"pending_actions": {
                  Row: {
                    "agent_run_date": string | null,"created_at": string | null,"created_by": string | null,"decided_at": string | null,"id": string,"kind": string,"payload": NonNullable<Json>,"result": Json | null,"session_id": string | null,"status": string,"summary": string
                  }
                  ComputedFields: never
                  Insert: {
                    "agent_run_date"?: string | null,"created_at"?: string | null,"created_by"?: string | null,"decided_at"?: string | null,"id"?: string,"kind": string,"payload": NonNullable<Json>,"result"?: Json | null,"session_id"?: string | null,"status"?: string,"summary": string
                  }
                  Update: {
                    "agent_run_date"?: string | null,"created_at"?: string | null,"created_by"?: string | null,"decided_at"?: string | null,"id"?: string,"kind"?: string,"payload"?: NonNullable<Json>,"result"?: Json | null,"session_id"?: string | null,"status"?: string,"summary"?: string
                  }
                  Relationships: [
                    {
      foreignKeyName: "pending_actions_agent_run_date_fkey"
      columns: ["agent_run_date"]
isOneToOne: false
      referencedRelation: "agent_runs"
      referencedColumns: ["run_date"]
    },{
      foreignKeyName: "pending_actions_created_by_fkey"
      columns: ["created_by"]
isOneToOne: false
      referencedRelation: "profiles"
      referencedColumns: ["id"]
    },{
      foreignKeyName: "pending_actions_session_id_fkey"
      columns: ["session_id"]
isOneToOne: false
      referencedRelation: "chat_sessions"
      referencedColumns: ["id"]
    }
                  ]
                },"profiles": {
                  Row: {
                    "full_name": string | null,"id": string,"role": string
                  }
                  ComputedFields: never
                  Insert: {
                    "full_name"?: string | null,"id": string,"role": string
                  }
                  Update: {
                    "full_name"?: string | null,"id"?: string,"role"?: string
                  }
                  Relationships: [
                    
                  ]
                },"reminders": {
                  Row: {
                    "application_id": string,"sent_at": string | null,"stage": string
                  }
                  ComputedFields: never
                  Insert: {
                    "application_id": string,"sent_at"?: string | null,"stage": string
                  }
                  Update: {
                    "application_id"?: string,"sent_at"?: string | null,"stage"?: string
                  }
                  Relationships: [
                    {
      foreignKeyName: "reminders_application_id_fkey"
      columns: ["application_id"]
isOneToOne: false
      referencedRelation: "applications"
      referencedColumns: ["id"]
    }
                  ]
                },"stage_events": {
                  Row: {
                    "application_id": string,"at": string,"by_user": string | null,"from_stage": string | null,"id": number,"to_stage": string
                  }
                  ComputedFields: never
                  Insert: {
                    "application_id": string,"at"?: string,"by_user"?: string | null,"from_stage"?: string | null,"id"?: number,"to_stage": string
                  }
                  Update: {
                    "application_id"?: string,"at"?: string,"by_user"?: string | null,"from_stage"?: string | null,"id"?: number,"to_stage"?: string
                  }
                  Relationships: [
                    {
      foreignKeyName: "stage_events_application_id_fkey"
      columns: ["application_id"]
isOneToOne: false
      referencedRelation: "applications"
      referencedColumns: ["id"]
    },{
      foreignKeyName: "stage_events_by_user_fkey"
      columns: ["by_user"]
isOneToOne: false
      referencedRelation: "profiles"
      referencedColumns: ["id"]
    }
                  ]
                },"email_messages": {
                  Row: {
                    "address": string,"application_id": string | null,"at": string,"body": string,"direction": string,"external_id": string | null,"handled_at": string | null,"id": number,"sent_by": string | null,"subject": string | null,"verified": boolean,"via": string
                  }
                  ComputedFields: never
                  Insert: {
                    "address": string,"application_id"?: string | null,"at"?: string,"body": string,"direction": string,"external_id"?: string | null,"handled_at"?: string | null,"id"?: number,"sent_by"?: string | null,"subject"?: string | null,"verified"?: boolean,"via"?: string
                  }
                  Update: {
                    "address"?: string,"application_id"?: string | null,"at"?: string,"body"?: string,"direction"?: string,"external_id"?: string | null,"handled_at"?: string | null,"id"?: number,"sent_by"?: string | null,"subject"?: string | null,"verified"?: boolean,"via"?: string
                  }
                  Relationships: []
                },"interview_slots": {
                  Row: {
                    "application_id": string | null,"created_at": string,"end_at": string,"id": string,"job_id": string,"start_at": string
                  }
                  ComputedFields: never
                  Insert: {
                    "application_id"?: string | null,"created_at"?: string,"end_at": string,"id"?: string,"job_id": string,"start_at": string
                  }
                  Update: {
                    "application_id"?: string | null,"created_at"?: string,"end_at"?: string,"id"?: string,"job_id"?: string,"start_at"?: string
                  }
                  Relationships: []
                },"whatsapp_messages": {
                  Row: {
                    "application_id": string | null,"at": string,"body": string,"direction": string,"external_id": string | null,"id": number,"phone_e164": string,"sent_by": string | null
                  }
                  ComputedFields: never
                  Insert: {
                    "application_id"?: string | null,"at"?: string,"body": string,"direction": string,"external_id"?: string | null,"id"?: number,"phone_e164": string,"sent_by"?: string | null
                  }
                  Update: {
                    "application_id"?: string | null,"at"?: string,"body"?: string,"direction"?: string,"external_id"?: string | null,"id"?: number,"phone_e164"?: string,"sent_by"?: string | null
                  }
                  Relationships: [
                    {
      foreignKeyName: "whatsapp_messages_application_id_fkey"
      columns: ["application_id"]
isOneToOne: false
      referencedRelation: "applications"
      referencedColumns: ["id"]
    }
                  ]
                }
          }
          Views: {
            "job_stats": {
                  Row: {
                    "ceo_decision": number | null,"confirming": number | null,"interview": number | null,"job_id": string,"last_activity": string | null,"offer": number | null,"review": number | null
                  }
                  ComputedFields: never
                  Relationships: [
                    {
      foreignKeyName: "applications_job_id_fkey"
      columns: ["job_id"]
isOneToOne: false
      referencedRelation: "jobs"
      referencedColumns: ["id"]
    }
                  ]
                }
          }
          Functions: {
            [_ in never]: never
          }
          Enums: {
            [_ in never]: never
          }
          CompositeTypes: {
            [_ in never]: never
          }
        }
}

type DatabaseWithoutInternals = Omit<Database, '__InternalSupabase'>

type DefaultSchema = DatabaseWithoutInternals[Extract<keyof Database, "public">]

export type Tables<
  DefaultSchemaTableNameOrOptions extends
    | keyof (DefaultSchema["Tables"] & DefaultSchema["Views"])
    | { schema: keyof DatabaseWithoutInternals },
  TableName extends DefaultSchemaTableNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof (DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"] &
        DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Views"])
    : never = never
> = DefaultSchemaTableNameOrOptions extends { schema: keyof DatabaseWithoutInternals }
  ? (DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"] &
      DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Views"])[TableName] extends {
      Row: infer R
    }
    ? R
    : never
  : DefaultSchemaTableNameOrOptions extends keyof (DefaultSchema["Tables"] & DefaultSchema["Views"])
  ? (DefaultSchema["Tables"] & DefaultSchema["Views"])[DefaultSchemaTableNameOrOptions] extends {
      Row: infer R
    }
    ? R
    : never
  : never

export type TablesInsert<
  DefaultSchemaTableNameOrOptions extends
    | keyof DefaultSchema["Tables"]
    | { schema: keyof DatabaseWithoutInternals },
  TableName extends DefaultSchemaTableNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"]
    : never = never
> = DefaultSchemaTableNameOrOptions extends { schema: keyof DatabaseWithoutInternals }
  ? DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"][TableName] extends {
      Insert: infer I
    }
    ? I
    : never
  : DefaultSchemaTableNameOrOptions extends keyof DefaultSchema["Tables"]
  ? DefaultSchema["Tables"][DefaultSchemaTableNameOrOptions] extends {
      Insert: infer I
    }
    ? I
    : never
  : never

export type TablesUpdate<
  DefaultSchemaTableNameOrOptions extends
    | keyof DefaultSchema["Tables"]
    | { schema: keyof DatabaseWithoutInternals },
  TableName extends DefaultSchemaTableNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"]
    : never = never
> = DefaultSchemaTableNameOrOptions extends { schema: keyof DatabaseWithoutInternals }
  ? DatabaseWithoutInternals[DefaultSchemaTableNameOrOptions["schema"]]["Tables"][TableName] extends {
      Update: infer U
    }
    ? U
    : never
  : DefaultSchemaTableNameOrOptions extends keyof DefaultSchema["Tables"]
  ? DefaultSchema["Tables"][DefaultSchemaTableNameOrOptions] extends {
      Update: infer U
    }
    ? U
    : never
  : never

export type Enums<
  DefaultSchemaEnumNameOrOptions extends
    | keyof DefaultSchema["Enums"]
    | { schema: keyof DatabaseWithoutInternals },
  EnumName extends DefaultSchemaEnumNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof DatabaseWithoutInternals[DefaultSchemaEnumNameOrOptions["schema"]]["Enums"]
    : never = never
> = DefaultSchemaEnumNameOrOptions extends { schema: keyof DatabaseWithoutInternals }
  ? DatabaseWithoutInternals[DefaultSchemaEnumNameOrOptions["schema"]]["Enums"][EnumName]
  : DefaultSchemaEnumNameOrOptions extends keyof DefaultSchema["Enums"]
  ? DefaultSchema["Enums"][DefaultSchemaEnumNameOrOptions]
  : never

export type CompositeTypes<
  PublicCompositeTypeNameOrOptions extends
    | keyof DefaultSchema["CompositeTypes"]
    | { schema: keyof DatabaseWithoutInternals },
  CompositeTypeName extends PublicCompositeTypeNameOrOptions extends {
    schema: keyof DatabaseWithoutInternals
  }
    ? keyof DatabaseWithoutInternals[PublicCompositeTypeNameOrOptions["schema"]]["CompositeTypes"]
    : never = never
> = PublicCompositeTypeNameOrOptions extends { schema: keyof DatabaseWithoutInternals }
  ? DatabaseWithoutInternals[PublicCompositeTypeNameOrOptions["schema"]]["CompositeTypes"][CompositeTypeName]
  : PublicCompositeTypeNameOrOptions extends keyof DefaultSchema["CompositeTypes"]
  ? DefaultSchema["CompositeTypes"][PublicCompositeTypeNameOrOptions]
  : never

export const Constants = {
  "graphql_public": {
          Enums: {
            
          }
        },"public": {
          Enums: {
            
          }
        }
} as const
