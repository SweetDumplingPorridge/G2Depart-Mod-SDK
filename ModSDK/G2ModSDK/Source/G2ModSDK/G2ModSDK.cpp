#include "G2ModSDK.h"
#include "Modules/ModuleManager.h"

#if WITH_EDITOR
#include "Editor.h"
#include "Engine/SkeletalMesh.h"
#include "Materials/MaterialInterface.h"
#include "Misc/CoreDelegates.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "Serialization/JsonSerializer.h"
#include "Subsystems/ImportSubsystem.h"

static bool BindSlots(USkeletalMesh* Mesh, const TMap<FString, FString>& Bindings)
{
    if (!Mesh || Bindings.Num() == 0)
    {
        return false;
    }

    TArray<FSkeletalMaterial> NewMaterials = Mesh->GetMaterials();

    TMap<FName, int32> SlotIndex;
    for (int32 Index = 0; Index < NewMaterials.Num(); ++Index)
    {
        const FName SlotName = NewMaterials[Index].MaterialSlotName;
        if (SlotIndex.Contains(SlotName))
        {
            return false;
        }
        SlotIndex.Add(SlotName, Index);
    }

    TSet<FName> BoundSlots;
    for (const TPair<FString, FString>& Binding : Bindings)
    {
        const FName SlotName(*Binding.Key);
        const int32* Slot = SlotIndex.Find(SlotName);
        if (!Slot || BoundSlots.Contains(SlotName))
        {
            return false;
        }
        BoundSlots.Add(SlotName);

        const FString& ObjectPath = Binding.Value;
        const int32 DotIndex = ObjectPath.Find(TEXT("."), ESearchCase::CaseSensitive, ESearchDir::FromEnd);
        if (!ObjectPath.StartsWith(TEXT("/Game/"), ESearchCase::CaseSensitive) || DotIndex == INDEX_NONE)
        {
            return false;
        }

        const FString PackagePath = ObjectPath.Left(DotIndex);
        const FString ObjectName = ObjectPath.Mid(DotIndex + 1);
        const FString LeafName = PackagePath.Mid(PackagePath.Find(TEXT("/"), ESearchCase::CaseSensitive, ESearchDir::FromEnd) + 1);
        if (!FPackageName::IsValidLongPackageName(PackagePath) || ObjectName.IsEmpty() || ObjectName != LeafName)
        {
            return false;
        }

        UMaterialInterface* Material = LoadObject<UMaterialInterface>(nullptr, *ObjectPath);
        if (!Material)
        {
            return false;
        }

        NewMaterials[*Slot].MaterialInterface = Material;
    }

    Mesh->Modify();
    Mesh->PreEditChange(static_cast<FProperty*>(nullptr));
    Mesh->SetMaterials(NewMaterials);
    Mesh->PostEditChange();
    Mesh->MarkPackageDirty();
    return true;
}
static void ApplyImportBindings(UFactory*, UObject* Asset)
{
    USkeletalMesh* Mesh = Cast<USkeletalMesh>(Asset);
    if (!Mesh) return;
    const FString Package = Mesh->GetOutermost()->GetName();
    if (!Package.StartsWith(TEXT("/Game/")) || !FPackageName::IsValidLongPackageName(Package)) return;
    const FString File = FPaths::ProjectDir() / TEXT("SourceAssets/MaterialBindings") / (Package.Mid(6) + TEXT(".json"));
    if (!FPaths::FileExists(File)) return;

    FString Text;
    TSharedPtr<FJsonObject> Object;
    TMap<FString, FString> Slots;
    if (FFileHelper::LoadFileToString(Text, *File) &&
        FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Object) && Object.IsValid())
    {
        for (const auto& Entry : Object->Values)
        {
            if (Entry.Value->Type != EJson::String)
            {
                Slots.Reset();
                break;
            }
            Slots.Add(Entry.Key, Entry.Value->AsString());
        }
    }
    if (!BindSlots(Mesh, Slots))
    {
        UE_LOG(LogTemp, Error, TEXT("G2ModSDK material bindings rejected for %s from %s"), *Package, *File);
    }
}
#endif

class FG2ModSDKModule : public FDefaultGameModuleImpl
{
#if WITH_EDITOR
    TWeakObjectPtr<UImportSubsystem> Imports;
    FDelegateHandle Handle;

    void RegisterImports()
    {
        if (!GEditor || Imports.IsValid() || IsRunningCommandlet()) return;
        Imports = GEditor->GetEditorSubsystem<UImportSubsystem>();
        if (Imports.IsValid())
            Handle = Imports->OnAssetPostImport.AddStatic(&ApplyImportBindings);
    }

public:
    virtual void StartupModule() override
    {
        FCoreDelegates::OnPostEngineInit.AddRaw(this, &FG2ModSDKModule::RegisterImports);
        if (GEditor) RegisterImports();
    }

    virtual void ShutdownModule() override
    {
        FCoreDelegates::OnPostEngineInit.RemoveAll(this);
        if (Imports.IsValid()) Imports->OnAssetPostImport.Remove(Handle);
    }
#endif
};

IMPLEMENT_PRIMARY_GAME_MODULE(FG2ModSDKModule, G2ModSDK, "G2ModSDK");
